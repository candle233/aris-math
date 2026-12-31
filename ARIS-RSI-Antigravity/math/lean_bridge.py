"""Rebuild, import and inspect Lean 4 theorems for a versioned ARIS goal.

Trusted local source only. Compiling Lean code is code execution, not sandboxing.
No receipt from this tool grants human or publication approval.
"""
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import tempfile
import uuid

import memory

ROOT = Path(__file__).resolve().parent
FORMAL = ROOT / "lean"
TOOL = "leanprover/lean4:v4.19.0"
COMMIT = "6caaee842e9495688c1567e78c0e68dbb96942aa"
POLICY = frozenset({"propext", "Classical.choice", "Quot.sound"})
CASES = ("f0", "f1", "xor", "t1", "t2", "operator")
POLARITY = {"direct": "+", "refutation": "-", "witness": "-", "characterization": None}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def fingerprint(obj):
    return digest(json.dumps(obj, sort_keys=True, ensure_ascii=False,
                             separators=(",", ":"), allow_nan=False).encode())


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path, obj):
    p = Path(path)
    if p.suffix != ".json":
        raise ValueError("a report must use a dedicated .json path")
    p.parent.mkdir(parents=True, exist_ok=True)
    # New paths only. Never overwrite earlier evidence or configuration.
    with p.open("x", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write("\n")


def case_dir(name):
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,47}", name):
        raise ValueError("invalid case name")
    return FORMAL / name


def init_case(db, case, ctx, goal, profile, relation, coverage):
    """Create a draft binding only when Spec.lean and Proof.lean already exist."""
    folder = case_dir(case)
    if relation not in POLARITY or not coverage.strip() or profile not in {"core", "mathlib"}:
        raise ValueError("expected relation, coverage and profile")
    spec = (folder/"Spec.lean").read_bytes()
    if not (folder/"Proof.lean").is_file():
        raise ValueError("provide Proof.lean first")
    with closing(memory.connect(db)) as c:
        g, s = memory.get(c, ctx, goal), memory.get(c, ctx, ctx)
    if g["kind"] != "goal" or s["kind"] != "context":
        raise ValueError("expected a goal and a context")
    obj = dict(case=case, ctx=ctx, goal=goal, goal_sha256=fingerprint(g),
               ctx_sha256=fingerprint(s), spec_sha256=digest(spec), profile=profile,
               relation=relation, polarity=POLARITY[relation],
               coverage=coverage)
    write_json(folder/"case.json", obj)
    return obj


def binding(c, name, candidate=None):
    folder = case_dir(name)
    record = read_json(folder/"case.json")
    spec = (folder/"Spec.lean").read_bytes()
    proof = (Path(candidate) if candidate else folder/"Proof.lean").read_bytes()
    scope = memory.get(c, record["ctx"], record["ctx"])
    goal = memory.get(c, record["ctx"], record["goal"])
    if not (record["case"] == name and record["profile"] in ("core","mathlib")
            and record["relation"] in POLARITY and record["polarity"]==POLARITY[record["relation"]]
            and isinstance(record["coverage"],str) and record["coverage"].strip()
            and scope["kind"]=="context" and goal["kind"]=="goal"
            and record["ctx_sha256"] == fingerprint(scope)
            and record["goal_sha256"] == fingerprint(goal)
            and record["spec_sha256"] == digest(spec)):
        raise ValueError("stale scope, goal, spec or profile")
    return record, spec, proof


def base_receipt():
    return dict(format="aris-lean-v1",run_id=uuid.uuid4().hex,status="INCOMPLETE",
                policy=sorted(POLICY),toolchain=TOOL,steps=[],
                semantic_review="PENDING",human_approval=None,proof_verdict=None)


def inputs(record, proof, auditor):
    result = dict(binding=record,proof_sha256=digest(proof),audit_sha256=digest(auditor),
                  bridge_sha256=digest(Path(__file__).read_bytes()),
                  toolchain_sha256=digest((ROOT/"lean-toolchain").read_bytes()))
    if record.get("relation")=="boolean_only":
        result["translation_sha256"]={f:digest((ROOT/f).read_bytes())
                                      for f in ("logic.py","lean_logic.py")}
    if record["profile"] == "mathlib":
        result["mathlib_lock"]=read_json(ROOT/"mathlib-env/sources.json")
        result["lakefile_sha256"]=digest((ROOT/"mathlib-env/lakefile.toml").read_bytes())
    return result


def math_paths():
    # Prefer a standard standalone mathlib checkout or the included Lake environment.
    # Build LEAN_PATH ourselves, never use arbitrary directories from an inherited path.
    env = os.getenv("ARIS_MATHLIB")
    root = (Path(env).expanduser().resolve() if env else
            ROOT/"mathlib-env/.lake/packages/mathlib")
    lock = read_json(ROOT/"mathlib-env/sources.json")
    for rel,h in lock["files"].items():
        if digest((root/rel).read_bytes()) != h:
            raise ValueError("mathlib checkout differs from pin: "+rel)
    if not (root/".lake/build/lib/lean/Mathlib/Analysis/SpecialFunctions/Trigonometric/Deriv.olean").is_file():
        raise FileNotFoundError("missing Mathlib oleans; see LEAN4_FORMALIZATION.md")
    pkg = root/".lake/packages" if env else ROOT/"mathlib-env/.lake/packages"
    dirs = [root/".lake/build/lib/lean"]
    for item in read_json(root/"lake-manifest.json")["packages"]:
        lib = pkg/item["name"]/".lake/build/lib/lean"
        if lib.is_dir():
            dirs.append(lib)
    return dirs


def verdict(audit):
    if (audit.get("declaration")!="ArisProof.result" or
        type(audit.get("matches")) is not bool or
        any(not isinstance(audit.get(k),str) or not audit[k] for k in ("expected","actual")) or
        any(not isinstance(audit.get(k),list) or
            any(not isinstance(x,str) for x in audit[k]) for k in ("axioms","spec_axioms"))):
        return "AUDIT_FAILED"
    if not audit["matches"]:
        return "TYPE_MISMATCH"
    axes = set(audit["axioms"] + audit["spec_axioms"])
    if "sorryAx" in axes:
        return "SORRY_REJECTED"
    if axes - POLICY:
        return "AXIOMS_REJECTED"
    return "KERNEL_CHECKED"


def execute(record, spec, proof, *, lean="lean", timeout=90, lookup=None):
    r = base_receipt()
    def finish(status, message=None):
        r["status"]=status
        if message: r["reason"]=message
        return r
    try:
        checker = (FORMAL/"Audit.lean").read_bytes()
        r.update(inputs(record,proof,checker))
        if digest(spec) != record["spec_sha256"]:
            return finish("STALE","spec digest changed")
        if (ROOT/"lean-toolchain").read_text(encoding="utf-8").strip()!=TOOL:
            return finish("UNAVAILABLE","toolchain file changed")
        exe = shutil.which(lean)
        if not exe:
            return finish("UNAVAILABLE","Lean not found on PATH")
        exe = os.path.abspath(exe)  # Preserve elan shims.
        if not (0 < timeout <= 1800):
            return finish("UNAVAILABLE","invalid timeout")
        with tempfile.TemporaryDirectory(prefix="aris-lean-") as tmp:
            wd=Path(tmp)
            (wd/"lean-toolchain").write_text(TOOL+"\n",encoding="utf-8")
            libs = math_paths() if record["profile"]=="mathlib" else []
            env = {k:v for k,v in os.environ.items() if k in {
                "PATH","HOME","ELAN_HOME","USERPROFILE","SYSTEMROOT","TEMP","TMP","TMPDIR",
                "LANG","LC_ALL","LD_LIBRARY_PATH","DYLD_LIBRARY_PATH"}}
            env["LEAN_PATH"]=os.pathsep.join(map(str,[wd,*libs]))
            def run(*args):
                step={"argv":["lean",*args]}
                r["steps"].append(step)
                result = subprocess.run([exe,*args],cwd=wd,env=env,timeout=timeout,
                                        capture_output=True,encoding="utf-8",errors="replace")
                step.update(exit=result.returncode,stdout=result.stdout[-24000:],stderr=result.stderr[-6000:])
                return result
            version=run("--version")
            git=run("--githash")
            r["lean_version"]=version.stdout.strip()
            r["lean_commit"]=git.stdout.strip()
            if (version.returncode or git.returncode or
                not r["lean_version"].startswith("Lean (version 4.19.0,") or r["lean_commit"]!=COMMIT):
                return finish("UNAVAILABLE","unexpected Lean version or build")
            (wd/"ArisSpec.lean").write_bytes(spec)
            (wd/"ArisImplementation.lean").write_bytes(proof)
            (wd/"Audit.lean").write_bytes(checker)
            if run("-j2","-o","ArisSpec.olean","ArisSpec.lean").returncode:
                return finish("SPEC_FAILED")
            if lookup is not None:
                if not lookup or len(lookup)>32 or any(not re.fullmatch(
                        r"[A-Za-z_][A-Za-z0-9_']*(?:\.[A-Za-z_][A-Za-z0-9_']*)*",x) for x in lookup):
                    return finish("LOOKUP_FAILED","expected 1–32 qualified identifiers")
                (wd/"Lookup.lean").write_text("import ArisSpec\n"+"".join(
                    "#check "+x+"\n" for x in lookup),encoding="utf-8")
                r["symbols"]=lookup
                return finish("LOOKUP_FAILED" if run("-j2","Lookup.lean").returncode else "LOOKUP_ONLY")
            if run("-j2","-o","ArisImplementation.olean","ArisImplementation.lean").returncode:
                return finish("PROOF_FAILED")
            out=run("-j2","Audit.lean")
            if out.returncode:
                return finish("AUDIT_FAILED")
            marks=[row[10:] for row in out.stdout.splitlines() if row.startswith("ARIS_JSON ")]
            if len(marks)!=1:
                return finish("AUDIT_FAILED","missing or ambiguous machine result")
            try:
                audit=json.loads(marks[0])
            except json.JSONDecodeError:
                return finish("AUDIT_FAILED","malformed audit")
            if not isinstance(audit,dict):
                return finish("AUDIT_FAILED")
            r["audit"]=audit
            status=verdict(audit)
            if status != "AUDIT_FAILED":
                r["unapproved_axioms"]=sorted(set(audit["axioms"]+audit["spec_axioms"])-POLICY)
            return finish(status)
    except subprocess.TimeoutExpired:
        return finish("TIMEOUT","subprocess time limit reached")
    except (ValueError,KeyError,OSError) as e:
        return finish("UNAVAILABLE",str(e))


def verify(db, case, candidate=None, **opts):
    try:
        with closing(memory.connect(db)) as c:
            record, spec, proof = binding(c,case,candidate)
    except (OSError,ValueError,KeyError,TypeError,sqlite3.Error) as e:
        return dict(base_receipt(),status="STALE",reason=str(e))
    return execute(record,spec,proof,**opts)


def search(db, case, paths, **opts):
    """Try supplied proof candidates in order, against the same frozen target."""
    if not 1 <= len(paths) <= 8:
        raise ValueError("give 1–8 alternative proofs")
    out = {"status":"NO_VERIFIED_ROUTE", "trials":[], "proof_verdict":None,
           "selected":None, "case":case}
    try:
        with closing(memory.connect(db)) as c:
            record, spec, _ = binding(c, case)
        for i, path in enumerate(paths):
            r = execute(record, spec, Path(path).read_bytes(), **opts)
            out["trials"].append({"file":Path(path).name, "report":r})
            if r["status"] == "KERNEL_CHECKED":
                out.update(status="ROUTE_FOUND", selected=i)
                break
            if r["status"] in {"UNAVAILABLE","STALE","SPEC_FAILED"}:
                out["status"]=r["status"]
                break
    except (OSError,ValueError,KeyError,TypeError,sqlite3.Error) as e:
        out.update(status="STALE",reason=str(e))
    return out


def reference(c,ctx,goal,report):
    """Attach a historical, unsigned reference only. Never change the evidence ledger."""
    stale = {"status":"STALE_OR_INVALID","proof_verdict":None}
    try:
        r=read_json(report)
        record,_,proof=binding(c,r["binding"]["case"])
        expected=inputs(record,proof,(FORMAL/"Audit.lean").read_bytes())
        if (ctx!=record["ctx"] or goal!=record["goal"] or
            r["format"]!="aris-lean-v1" or not re.fullmatch("[a-f0-9]{32}",r["run_id"]) or
            r["proof_verdict"] is not None or r["human_approval"] is not None or
            r["semantic_review"]!="PENDING" or r["unapproved_axioms"]!=[] or
            r["policy"]!=sorted(POLICY) or
            r["toolchain"]!=TOOL or r["lean_commit"]!=COMMIT or
            any(r[k]!=v for k,v in expected.items()) or
            r["status"]!="KERNEL_CHECKED" or verdict(r["audit"])!="KERNEL_CHECKED" or
            [s["exit"] for s in r["steps"]]!=[0]*5 or
            r["steps"][-1]["argv"]!=["lean","-j2","Audit.lean"]):
            return stale
        return {"status":"RECORDED_KERNEL_CHECK","case":record["case"],
                "polarity":record["polarity"],"relation":record["relation"],
                "coverage":record["coverage"],"run_id":r["run_id"],
                "unsigned":True,"semantic_review":"PENDING","proof_verdict":None}
    except (OSError,ValueError,TypeError,KeyError,AttributeError,IndexError):
        return stale


def main():
    a=argparse.ArgumentParser(description=__doc__)
    subs=a.add_subparsers(dest="operation",required=True)
    for cmd in ("verify","lookup","init","logic","search"):
        p=subs.add_parser(cmd)
        if cmd!="logic":
            p.add_argument("db")
            p.add_argument("case")
        else:
            p.add_argument("formula",type=json.loads)
        if cmd=="init":
            p.add_argument("ctx")
            p.add_argument("goal")
            p.add_argument("--profile",choices=["core","mathlib"],default="core")
            p.add_argument("--relation",choices=["direct","refutation","witness","characterization"],required=True)
            p.add_argument("--coverage",required=True)
            continue
        p.add_argument("--lean",default="lean")
        p.add_argument("--timeout",type=int,default=90)
        p.add_argument("--out",type=Path)
        if cmd=="search":p.add_argument("paths",type=Path,nargs="+")
        if cmd=="verify":p.add_argument("--candidate",type=Path)
        if cmd=="lookup":p.add_argument("symbols",nargs="+")
    opts=a.parse_args()
    try:
        if opts.operation=="init":
            print(memory.pack(init_case(opts.db,opts.case,opts.ctx,opts.goal,opts.profile,
                                        opts.relation,opts.coverage)))
            return 0
        if opts.operation=="logic":
            from lean_logic import prove
            result=prove(opts.formula,opts.lean,opts.timeout)
        elif opts.operation=="search":
            result=search(opts.db,opts.case,opts.paths,lean=opts.lean,timeout=opts.timeout)
        else:
            result=verify(opts.db,opts.case,getattr(opts,"candidate",None),
                          lookup=getattr(opts,"symbols",None),lean=opts.lean,timeout=opts.timeout)
        if opts.out:
            write_json(opts.out,result)
        print(json.dumps(result,ensure_ascii=False,indent=2))
        if result["status"] in {"KERNEL_CHECKED","LOOKUP_ONLY","ROUTE_FOUND"}: return 0
        if result["status"] in {"STALE","UNAVAILABLE","TIMEOUT"}: return 2
        return 1
    except (OSError,ValueError,KeyError,sqlite3.Error) as ex:
        print(memory.pack({"status":"INPUT_ERROR","reason":str(ex)}))
        return 2


if __name__=="__main__":
    raise SystemExit(main())

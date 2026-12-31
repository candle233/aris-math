"""Reproducible offline dispatch, storage and recovery measurements (no model calls)."""
import argparse
import hashlib
import json
from pathlib import Path
from statistics import median
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

ABSTRACT = "光滑且关于 u 一致强凸的目标族，最优解映射一致收敛到可微极限，是否蕴含导数逐点收敛？"
DEFAULT = ("0<h<=1, u,x in R, p,q>0. J_h(u,x)=(u-x-h^p*sin(x/h^q))^2/2. "
           "Does uniform convergence of minimizers of uniformly strongly convex losses "
           "imply pointwise convergence of their derivatives? Check x(w)=w^2.")


def measure(root, name, question, tokenize):
    from tools.math_loop.calculus import solve, specification
    from tools.math_loop.journal import digest, encode
    from tools.math_loop.session import Session

    owner = Session(root, "size")
    if question:
        owner.start(**specification(question), max_steps=6, memory=False, source=question)
    else:
        owner.start("C@1", "T@1", [
            dict(id="C@1", ctx="C@1", kind="context", name="test", logic="classical", assumptions=["x in [0,1]"]),
            dict(id="T@1", ctx="C@1", kind="goal", name="test", statement="Estimate the approximation error.")
        ], max_steps=60, memory=False)
    requests, responses, times, samples = [], [], [], []

    def capture(task):
        requests.append(encode(task))
        i = task["attempt"]
        response = solve(task) if question else dict(
            type="observation", target=task["target"], source_ref=f"probe:{i:03d}",
            detail=f"第{i:03d}项。" + "在固定的参数区间上，核对误差项与离散尺度的关系。" * 16)
        responses.append(encode(response))
        return response

    while True:
        begin = perf_counter()
        result = owner.run(capture, source="local-calculus" if question else "local",
                           limit=None if question else 1)
        times.append((perf_counter() - begin) * 1000)
        n = result["steps"]
        if question or n in (6, 30, 60):
            start_read = perf_counter()
            recovered = Session(root, "size").status()
            read_ms = 1000 * (perf_counter() - start_read)
            if recovered != result or result["history"] != [json.loads(x) for x in responses]:
                raise RuntimeError("recovery mismatch")
            samples.append(dict(case=name, steps=n, status=result["status"], ms=sum(times),
                                cold_status_ms=read_ms, last5_step_ms=None if question else median(times[-5:]),
                                db_bytes=owner.journal.path.stat().st_size,
                                disk_bytes=sum(p.stat().st_size for p in root.rglob("*") if p.is_file()),
                                last_bytes=len(requests[-1].encode()),
                                request_bytes=sum(len(x.encode()) for x in requests),
                                reply_bytes=sum(len(x.encode()) for x in responses),
                                result_digest=digest([result[k] for k in (
                                    "history", "status", "steps", "findings", "dispatch_targets",
                                    "pivot", "proof_verdict", "current_reuse", "budget")])))
        if question or result["status"] != "RUNNING":
            break
    if (question and result["status"] != "WAIT_REVIEW") or (not question and n != 60):
        raise RuntimeError(f"unexpected stopping point: {name} {n} {result['status']}")
    if tokenize:
        cumulative = [len(tokenize(x)) for x in requests]
        for sample in samples:
            sample["request_tokens"] = sum(cumulative[:sample["steps"]])
    return samples


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--question-file", type=Path)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--tokens", action="store_true", help="optional tiktoken o200k_base counts, outside timer")
    args = parser.parse_args()
    sys.path.insert(0, str(args.repo.resolve()))
    tokenizer = None
    if args.tokens:
        import tiktoken
        tokenizer = tiktoken.get_encoding("o200k_base").encode_ordinary
    question = args.question_file.read_text(encoding="utf-8-sig") if args.question_file else DEFAULT
    cases = [("history", None), ("abstract", ABSTRACT), ("wave", question),
             ("cosine", question.replace("sin(", "cos("))]
    trials = []
    for _ in range(args.repeats):
        trial = []
        for name, text in cases:
            with TemporaryDirectory(prefix="math-bench-") as folder:
                trial.extend(measure(Path(folder), name, text, tokenizer))
        trials.append(trial)
    rows = []
    for group in zip(*trials):
        if len({r["result_digest"] for r in group}) != 1:
            raise RuntimeError("inconsistent results across repetitions")
        rows.append({k: round(median(r[k] for r in group), 3) if isinstance(v, (float, int)) else v
                     for k, v in group[0].items()})
    print(json.dumps(dict(medians=rows, trials=trials, python=sys.version,
                          question_sha256=hashlib.sha256(question.encode()).hexdigest(),
                          benchmark_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()), indent=2))


if __name__ == "__main__":
    main()

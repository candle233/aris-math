"""Autoformalize a bounded classical propositional JSON tree into Lean.
The original atom strings are data. Only internally generated names enter Lean.
"""
from itertools import product
from logic import variables, _value
from lean_bridge import digest, execute


def emit(tree,names):
    op,*args=tree
    if op=="atom": return names[args[0]]
    xs=[emit(t,names) for t in args]
    if op=="not": return f"(¬{xs[0]})"
    if op in ("and","or","iff","implies"):
        join={"and":" ∧ ","or":" ∨ ","iff":" ↔ ","implies":" → "}[op]
        return "("+join.join(xs)+")"
    if op in ("xor","parity"):
        e=xs[0]
        for x in xs[1:]:
            e=f"(¬({e} ↔ {x}))"
        return e
    if op=="exactly_one":
        at_least="("+" ∨ ".join(xs)+")"
        pairs=[f"(¬({a} ∧ {b}))" for j,a in enumerate(xs) for b in xs[j+1:]]
        return "("+" ∧ ".join([at_least]+pairs)+")"
    raise ValueError(op)


def count(expr, depth=0):
    if not isinstance(expr,list) or not expr or depth>12 or len(expr)>9:
        raise ValueError("limit: tree depth 12, arity 8")
    if expr[0]=="atom": return 1
    return 1+sum(count(x,depth+1) for x in expr[1:])


def translate(expr):
    if count(expr)>48:
        raise ValueError("limit: 48 AST nodes")
    names=sorted(variables(expr))
    if len(names)>6:
        raise ValueError("limit: 6 distinct atoms")
    env={x:f"p{i}" for i,x in enumerate(names)}
    body=emit(expr,env)
    if len(body)>6500: raise ValueError("expanded formula too large")
    bind=" ".join(env.values())
    examples={}
    for vals in product((False,True),repeat=len(names)):
        examples.setdefault(_value(expr,dict(zip(names,vals))),vals)
    if len(examples)==2:
        claim=f"(∃ {bind} : Prop, {body}) ∧ (∃ {bind} : Prop, ¬{body})"
        cls="CONTINGENT"
        tactics="  constructor\n"
        for value in (True,False):
            terms=", ".join("True" if b else "False" for b in examples[value])
            tactics+=f"  · exact ⟨{terms}, by simp⟩\n"
    else:
        cls="TAUTOLOGY" if True in examples else "CONTRADICTION"
        claim=f"∀ {bind} : Prop, " + (body if True in examples else "¬"+body)
        tactics=f"  intro {bind}\n  classical\n  "
        tactics+=" <;> ".join(f"by_cases h{i} : p{i}" for i in range(len(names)))
        tactics+=" <;> simp_all\n"
    spec=f"def ArisSpec.target : Prop := {claim}\n"
    proof="import ArisSpec\n\ntheorem ArisProof.result : ArisSpec.target := by\n"+tactics
    return env,cls,spec,proof


def prove(expr,lean="lean",timeout=90):
    env,cls,spec,proof=translate(expr)
    record={"case":"boolean_fragment","profile":"core","atoms":env,
            "bool_expr":expr,"spec_sha256":digest(spec.encode()),
            "candidate_class":cls,"relation":"boolean_only","polarity":None}
    result=execute(record,spec.encode(),proof.encode(),lean=lean,timeout=timeout)
    result["generated_sources"]={"ArisSpec.lean":spec,"ArisImplementation.lean":proof}
    if result["status"]=="KERNEL_CHECKED":
        result["checked_class"]=cls
    return result

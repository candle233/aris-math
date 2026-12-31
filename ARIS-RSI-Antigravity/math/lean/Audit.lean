import Lean
import ArisSpec
import ArisImplementation

open Lean Elab Command

-- This file runs in a separate process, after both .olean files have been built.
-- The target declaration must come from ArisImplementation, with a type
-- structurally equal (up to binder names) to the locked proposition.
run_cmd do
  let env ← getEnv
  let some (.defnInfo spec) := env.find? `ArisSpec.target
    | throwError "expected ArisSpec.target to be a definition"
  let some (.thmInfo thm) := env.find? `ArisProof.result
    | throwError "expected ArisProof.result to be a theorem"
  unless env.getModuleIdxFor? spec.name == env.getModuleIdx? `ArisSpec &&
         (env.getModuleIdx? `ArisSpec).isSome &&
         env.getModuleIdxFor? thm.name == env.getModuleIdx? `ArisImplementation &&
         (env.getModuleIdx? `ArisImplementation).isSome do
    throwError "unexpected declaration origins"
  unless spec.type == mkSort .zero && spec.levelParams.isEmpty do
    throwError "expected a closed Prop without universe parameters"
  let aligned := thm.levelParams.isEmpty &&
    (thm.type == spec.value || thm.type == mkConst spec.name)
  let axioms ← collectAxioms thm.name
  let specAxioms ← collectAxioms spec.name
  let (expected, actual) ← liftTermElabM do
    return (toString (← Meta.ppExpr spec.value), toString (← Meta.ppExpr thm.type))
  let result := Json.mkObj [
    ("declaration", toJson thm.name.toString),
    ("matches", toJson aligned), ("expected", toJson expected), ("actual", toJson actual),
    ("axioms", toJson (axioms.map Name.toString)),
    ("spec_axioms", toJson (specAxioms.map Name.toString))]
  IO.println ("ARIS_JSON " ++ result.compress)

#check ArisProof.result
#print axioms ArisProof.result

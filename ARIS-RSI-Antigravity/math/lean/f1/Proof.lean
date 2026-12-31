import ArisSpec
open ArisSpec

theorem ArisProof.result : feasible payoff := by
  constructor
  · intro a b h
    exact congrArg payoff (show a = b from h)
  · intro w
    cases w <;> decide

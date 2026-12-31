-- This characterizes XOR. It does not assert that XOR holds for arbitrary P and Q.
def ArisSpec.target : Prop :=
  ∀ p q : Prop, ((p ∨ q) ∧ ¬(p ∧ q)) ↔ ((p ∧ ¬q) ∨ (¬p ∧ q))

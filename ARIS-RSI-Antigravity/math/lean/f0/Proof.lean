import ArisSpec
open ArisSpec

theorem ArisProof.result : ¬ feasible payoff := by
  intro admissible
  have same : payoff false = payoff true := admissible.1 false true rfl
  exact (by decide : payoff false ≠ payoff true) same

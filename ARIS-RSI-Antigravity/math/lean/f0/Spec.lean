-- Two states, ±1. Observations made before trading are identical.
namespace ArisSpec
def payoff (w : Bool) : Int := if w then 1 else -1
def obs (_ : Bool) : Bool := false
def feasible (q : Bool → Int) : Prop :=
  (∀ a b, obs a = obs b → q a = q b) ∧ (∀ w, -1 ≤ q w ∧ q w ≤ 1)
def target : Prop := ¬ feasible payoff
end ArisSpec

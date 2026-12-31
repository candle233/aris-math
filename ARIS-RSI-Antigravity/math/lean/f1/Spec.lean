-- Same two states and identical position bound. Observation reveals the state.
namespace ArisSpec
def payoff (w : Bool) : Int := if w then 1 else -1
def obs (w : Bool) : Bool := w
def feasible (q : Bool → Int) : Prop :=
  (∀ a b, obs a = obs b → q a = q b) ∧ (∀ w, -1 ≤ q w ∧ q w ≤ 1)
def target : Prop := feasible payoff
end ArisSpec

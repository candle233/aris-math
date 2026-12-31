import Mathlib.Analysis.SpecialFunctions.Trigonometric.Deriv
import Mathlib.Tactic.FieldSimp
import Mathlib.Tactic.Ring

noncomputable section
namespace ArisSpec

def sol (h θ : ℝ) := h^2 * Real.sin (θ / h)
def obj (h θ u : ℝ) := (u - sol h θ)^2 / 2

-- Include differentiability and a pointwise bound explicitly: deriv alone is total.
def target : Prop :=
  ∀ h : ℝ, 0 < h → h ≤ 1 →
    (∀ θ u : ℝ, obj h θ (sol h θ) ≤ obj h θ u ∧
        (obj h θ u = obj h θ (sol h θ) ↔ u = sol h θ)) ∧
    (∀ θ : ℝ, HasDerivAt (sol h) (h * Real.cos (θ / h)) θ ∧
        |deriv (sol h) θ| ≤ h) ∧
    sSup (Set.range (fun θ : ℝ => |deriv (sol h) θ|)) = h
end ArisSpec

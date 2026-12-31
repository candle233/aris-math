import Mathlib.Analysis.SpecialFunctions.Trigonometric.Deriv
import Mathlib.Tactic.FieldSimp
import Mathlib.Tactic.Ring

noncomputable section
open Filter Topology
namespace ArisSpec

def sol (h θ : ℝ) := h * Real.sin (θ / h)
def obj (h θ u : ℝ) := (u - sol h θ)^2 / 2
def zeroSol (_ : ℝ) := (0 : ℝ)

-- Explicit witness, including the strong convexity identity and all limits.
def target : Prop :=
  (∀ h : ℝ, 0 < h →
    ContDiff ℝ ⊤ (fun p : ℝ × ℝ => obj h p.1 p.2) ∧
    (∀ θ u v a : ℝ, obj h θ (a*u+(1-a)*v) =
      a*obj h θ u+(1-a)*obj h θ v-a*(1-a)*(u-v)^2/2) ∧
    (∀ θ u : ℝ, obj h θ (sol h θ) ≤ obj h θ u ∧
         (obj h θ u = obj h θ (sol h θ) ↔ u = sol h θ)) ∧
    (∀ θ : ℝ, HasDerivAt (sol h) (Real.cos (θ/h)) θ ∧ |sol h θ| ≤ h)) ∧
  (∀ ε : ℝ, 0 < ε → ∃ δ : ℝ, 0 < δ ∧ ∀ h : ℝ, 0 < h → h < δ →
    ∀ θ : ℝ, |sol h θ - zeroSol θ| < ε) ∧
  HasDerivAt zeroSol 0 0 ∧
  ¬ Tendsto (fun h : ℝ => deriv (sol h) 0) (𝓝[>] (0 : ℝ)) (𝓝 (deriv zeroSol 0))

end ArisSpec

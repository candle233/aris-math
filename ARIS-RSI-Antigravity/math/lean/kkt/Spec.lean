import Mathlib.Analysis.NormedSpace.OperatorNorm.Basic
import Mathlib.Tactic.Ring

noncomputable section
namespace ArisSpec

def cost {ι : Type} [Fintype ι] (a b x : ι → ℝ) : ℝ :=
  ∑ i, (a i * x i ^ 2 / 2 - b i * x i)

def feasible {ι : Type} [Fintype ι] (l u : ι → ℝ) (budget : ℝ) (x : ι → ℝ) : Prop :=
  (∑ i, x i) = budget ∧ ∀ i, l i ≤ x i ∧ x i ≤ u i

-- A sufficient certificate. It does not assert existence of a KKT tuple.
def target : Prop :=
  ∀ (ι : Type) [Fintype ι] (a b l u x μ ν : ι → ℝ) (p budget : ℝ),
    (∀ i, 0 < a i) →
    feasible l u budget x →
    (∀ i, 0 ≤ μ i ∧ 0 ≤ ν i ∧
       a i * x i - b i + p - μ i + ν i = 0 ∧
       μ i * (x i - l i) = 0 ∧ ν i * (u i - x i) = 0) →
    ∀ y, feasible l u budget y → y ≠ x → cost a b x < cost a b y
end ArisSpec

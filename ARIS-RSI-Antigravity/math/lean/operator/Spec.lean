import Mathlib.Analysis.NormedSpace.OperatorNorm.Basic
import Mathlib.Tactic.Abel

noncomputable section
namespace ArisSpec
def sensitivity {X Y P : Type}
    [NormedAddCommGroup X] [NormedSpace ℝ X] [NormedAddCommGroup Y] [NormedSpace ℝ Y]
    [NormedAddCommGroup P] [NormedSpace ℝ P] (A : X ≃L[ℝ] Y) (B : P →L[ℝ] Y) :
    P →L[ℝ] X := -(A.symm.toContinuousLinearMap.comp B)

-- Fixed spaces. All constants are uniform on K. Hold h fixed throughout.
def target : Prop :=
  ∀ (X Y P : Type) [NormedAddCommGroup X] [NormedSpace ℝ X]
    [NormedAddCommGroup Y] [NormedSpace ℝ Y] [NormedAddCommGroup P] [NormedSpace ℝ P]
    (K : Set P), K.Nonempty →
    ∀ (Ah A : K → X ≃L[ℝ] Y) (Bh B : K → P →L[ℝ] Y) (M L a b : ℝ),
    (∀ t : K, ‖(Ah t).symm.toContinuousLinearMap‖ ≤ M) →
    (∀ t : K, ‖sensitivity (A t) (B t)‖ ≤ L) →
    (∀ t : K, ‖(Ah t).toContinuousLinearMap - (A t).toContinuousLinearMap‖ ≤ a) →
    (∀ t : K, ‖Bh t - B t‖ ≤ b) →
    sSup (Set.range (fun t : K =>
      ‖sensitivity (Ah t) (Bh t) - sensitivity (A t) (B t)‖)) ≤ M * (b + L * a)
end ArisSpec

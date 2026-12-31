import Mathlib.Analysis.NormedSpace.OperatorNorm.Basic
import Mathlib.Tactic.Abel

noncomputable section
namespace ArisSpec

-- One h and one parameter point. No common ambient space or finite dimension assumed.
def target : Prop :=
  ∀ (P X Xh Yh : Type) [NormedAddCommGroup P] [NormedSpace ℝ P]
    [NormedAddCommGroup X] [NormedSpace ℝ X] [NormedAddCommGroup Xh] [NormedSpace ℝ Xh]
    [NormedAddCommGroup Yh] [NormedSpace ℝ Yh]
    (A : Xh ≃L[ℝ] Yh) (B : P →L[ℝ] Yh) (D : P →L[ℝ] X)
    (I : Xh →L[ℝ] X) (R : X →L[ℝ] Xh),
    let Dh := -(A.symm.toContinuousLinearMap.comp B)
    ‖I.comp Dh - D‖ ≤
      ‖I‖ * ‖A.symm.toContinuousLinearMap‖ *
        ‖B + A.toContinuousLinearMap.comp (R.comp D)‖ + ‖I.comp (R.comp D) - D‖
end ArisSpec

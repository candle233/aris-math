import ArisSpec
namespace ArisProof

theorem result : ArisSpec.target := by
  intro P X Xh Yh _ _ _ _ _ _ _ _ A B D I R
  let T := A.symm.toContinuousLinearMap
  let E := B + A.toContinuousLinearMap.comp (R.comp D)
  let Q := I.comp (R.comp D) - D
  have split : I.comp (-(T.comp B)) - D = -((I.comp T).comp E) + Q := by
    ext x
    simp [T,E,Q]
    abel
  change ‖I.comp (-(T.comp B)) - D‖ ≤ ‖I‖ * ‖T‖ * ‖E‖ + ‖Q‖
  rw [split]
  apply (norm_add_le _ _).trans
  rw [norm_neg]
  exact add_le_add (((I.comp T).opNorm_comp_le E).trans
    (mul_le_mul_of_nonneg_right (I.opNorm_comp_le T) (norm_nonneg E))) le_rfl
end ArisProof

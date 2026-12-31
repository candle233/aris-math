import ArisSpec
open ArisSpec
namespace ArisProof

private theorem residual {X Y P : Type}
    [NormedAddCommGroup X] [NormedSpace ℝ X] [NormedAddCommGroup Y] [NormedSpace ℝ Y]
    [NormedAddCommGroup P] [NormedSpace ℝ P] (Ah A : X ≃L[ℝ] Y) (Bh B : P →L[ℝ] Y) :
    sensitivity Ah Bh - sensitivity A B =
      Ah.symm.toContinuousLinearMap.comp
        ((B - Bh) - (Ah.toContinuousLinearMap - A.toContinuousLinearMap).comp (sensitivity A B)) := by
  ext x
  apply Ah.injective
  simp [sensitivity]
  abel

theorem result : ArisSpec.target := by
  intro X Y P _ _ _ _ _ _ K hK Ah A Bh B M L a b hM hL ha hb
  obtain ⟨x, hx⟩ := hK
  apply csSup_le
  · exact ⟨_, ⟨⟨x, hx⟩, rfl⟩⟩
  rintro _ ⟨t, rfl⟩
  let C := (Ah t).toContinuousLinearMap - (A t).toContinuousLinearMap
  let D := sensitivity (A t) (B t)
  have hc : ‖C.comp D‖ ≤ L * a := by
    rw [mul_comm]
    exact (C.opNorm_comp_le D).trans
      (mul_le_mul (ha t) (hL t) (norm_nonneg _) ((norm_nonneg _).trans (ha t)))
  have hb' : ‖B t - Bh t‖ ≤ b := by rw [norm_sub_rev]; exact hb t
  have hr : ‖(B t - Bh t) - C.comp D‖ ≤ b + L * a := norm_sub_le_of_le hb' hc
  change ‖sensitivity (Ah t) (Bh t) - sensitivity (A t) (B t)‖ ≤ _
  rw [residual]
  exact (ContinuousLinearMap.opNorm_comp_le _ _).trans
    (mul_le_mul (hM t) hr (norm_nonneg _) ((norm_nonneg _).trans (hM t)))
end ArisProof

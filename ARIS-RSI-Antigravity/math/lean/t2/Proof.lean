import ArisSpec

noncomputable section
open ArisSpec

namespace ArisProof

theorem minimum (h θ u : ℝ) :
    obj h θ (sol h θ) ≤ obj h θ u ∧
    (obj h θ u = obj h θ (sol h θ) ↔ u = sol h θ) := by
  have atMin : obj h θ (sol h θ) = 0 := by simp [obj]
  rw [atMin]
  constructor
  · exact div_nonneg (sq_nonneg _) (by norm_num)
  · simp [obj, sub_eq_zero]

theorem gradient {h : ℝ} (hh : 0 < h) (θ : ℝ) :
    HasDerivAt (sol h) (h * Real.cos (θ / h)) θ := by
  have raw := (((hasDerivAt_id' θ).div_const h).sin).const_mul (h^2)
  have cancel : h^2 * (Real.cos (θ/h) * (1 / h)) = h * Real.cos (θ/h) := by
    field_simp [ne_of_gt hh]
    ring
  rw [cancel] at raw
  exact raw

theorem result : ArisSpec.target := by
  intro h hh _
  have bound (θ : ℝ) : |deriv (sol h) θ| ≤ h := by
    rw [(gradient hh θ).deriv, abs_mul, abs_of_pos hh]
    exact mul_le_of_le_one_right hh.le (Real.abs_cos_le_one _)
  refine ⟨minimum h, fun θ => ⟨gradient hh θ, bound θ⟩, ?_⟩
  let S := Set.range (fun θ : ℝ => |deriv (sol h) θ|)
  have attained : h ∈ S := by
    refine ⟨0, ?_⟩
    simp [(gradient hh 0).deriv, abs_of_pos hh]
  have upper : ∀ b ∈ S, b ≤ h := by
    rintro _ ⟨θ, rfl⟩
    exact bound θ
  exact le_antisymm (csSup_le ⟨h, attained⟩ upper) (le_csSup ⟨h, upper⟩ attained)

end ArisProof

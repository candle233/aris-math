import ArisSpec
noncomputable section
open Filter Topology ArisSpec

namespace ArisProof

theorem gradient {h : ℝ} (hh : 0 < h) (θ : ℝ) :
    HasDerivAt (sol h) (Real.cos (θ / h)) θ := by
  have raw := (((hasDerivAt_id' θ).div_const h).sin).const_mul h
  have cancel : h * (Real.cos (θ/h) * (1 / h)) = Real.cos (θ/h) := by
    field_simp [ne_of_gt hh]
  rw [cancel] at raw
  exact raw

theorem bound {h : ℝ} (hh : 0 < h) (θ : ℝ) : |sol h θ| ≤ h := by
  rw [sol, abs_mul, abs_of_pos hh]
  exact mul_le_of_le_one_right hh.le (Real.abs_sin_le_one _)

theorem result : ArisSpec.target := by
  have hz : HasDerivAt zeroSol 0 0 := hasDerivAt_const _ _
  refine ⟨?_, ?_, hz, ?_⟩
  · intro h hh
    refine ⟨?_, ?_, ?_, fun θ => ⟨gradient hh θ, bound hh θ⟩⟩
    · unfold obj sol
      have hc : ContDiff ℝ ⊤ (fun _ : ℝ × ℝ => h) := contDiff_const
      have hf : ContDiff ℝ ⊤ (fun p : ℝ × ℝ => p.1) := contDiff_fst
      have hs : ContDiff ℝ ⊤ (fun p : ℝ × ℝ => p.2) := contDiff_snd
      exact ((hs.sub (hc.mul (hf.div_const h).sin)).pow 2).div_const 2
    · intro θ u v a
      unfold obj
      ring
    · intro θ u
      have eq0 : obj h θ (sol h θ) = 0 := by simp [obj]
      rw [eq0]
      constructor
      · exact div_nonneg (sq_nonneg _) (by norm_num)
      · simp [obj, sub_eq_zero]
  · intro ε hε
    refine ⟨ε, hε, ?_⟩
    intro h hh hlt θ
    simpa [zeroSol] using (lt_of_le_of_lt (bound hh θ) hlt)
  · intro wrong
    have h1 : Tendsto (fun h : ℝ => deriv (sol h) 0) (𝓝[>] (0:ℝ)) (𝓝 (1:ℝ)) := by
      apply tendsto_const_nhds.congr'
      filter_upwards [self_mem_nhdsWithin] with h hh
      have hp : 0 < h := hh
      simp [(gradient hp 0).deriv]
    have eq := tendsto_nhds_unique h1 wrong
    rw [hz.deriv] at eq
    exact one_ne_zero eq

end ArisProof

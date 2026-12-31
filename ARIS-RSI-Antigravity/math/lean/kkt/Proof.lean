import ArisSpec
open ArisSpec
namespace ArisProof

theorem result : ArisSpec.target := by
  intro ι _ a b l u x μ ν p budget ha hx hk y hy hne
  let gap := fun i => (a i * y i ^ 2 / 2 - b i * y i) -
    (a i * x i ^ 2 / 2 - b i * x i) + p * (y i - x i)
  have lb (i : ι) : a i * (y i - x i)^2 / 2 ≤ gap i := by
    obtain ⟨hm,hn,hs,hc,hd⟩ := hk i
    have eq : gap i = a i * (y i - x i)^2 / 2 +
        (μ i * (y i - l i) + ν i * (u i - y i)) := by
      calc
        gap i = a i * (y i - x i)^2 / 2 + (μ i * (y i - l i) + ν i * (u i - y i)) +
            (a i * x i - b i + p - μ i + ν i) * (y i - x i) -
            μ i * (x i - l i) - ν i * (u i - x i) := by dsimp [gap]; ring
        _ = _ := by simp only [hs,hc,hd,zero_mul,add_zero,sub_zero]
    rw [eq]
    exact le_add_of_nonneg_right (add_nonneg
      (mul_nonneg hm (sub_nonneg.mpr (hy.2 i).1))
      (mul_nonneg hn (sub_nonneg.mpr (hy.2 i).2)))
  obtain ⟨k,hk'⟩ := Function.ne_iff.mp hne
  have nonneg (i : ι) : 0 ≤ gap i :=
    (div_nonneg (mul_nonneg (ha i).le (sq_nonneg _)) (by norm_num)).trans (lb i)
  have pos : 0 < gap k :=
    lt_of_lt_of_le (div_pos (mul_pos (ha k) (sq_pos_of_ne_zero (sub_ne_zero.mpr hk')))
      (by norm_num)) (lb k)
  have hsum : 0 < ∑ i, gap i :=
    Finset.sum_pos' (fun i _ => nonneg i) ⟨k, Finset.mem_univ _, pos⟩
  have htotal : (∑ i, gap i) = cost a b y - cost a b x := by
    have hz : (∑ i, (y i - x i)) = 0 := by
      rw [Finset.sum_sub_distrib, hx.1, hy.1, sub_self]
    unfold gap
    rw [Finset.sum_add_distrib, Finset.sum_sub_distrib, ← Finset.mul_sum, hz, mul_zero, add_zero]
    rfl
  rw [htotal] at hsum
  exact sub_pos.mp hsum
end ArisProof

import Mathlib.Topology.MetricSpace.Pseudo.Lemmas
import Mathlib.Topology.MetricSpace.Pseudo.Basic
import Mathlib.Topology.MetricSpace.Pseudo.Constructions
import Mathlib.Topology.Order.OrderClosed
import Mathlib.Tactic.Linarith

/- An independent worked lemma for Lean 4.19.0 with Mathlib v4.19.0.
   Pointwise convergence plus a common modulus on a compact set.
   No conclusion on arbitrary bounded sets is made. -/
open Filter Topology Set

namespace ArisAnalysis
theorem compactUniform {X Y : Type*} [PseudoMetricSpace X] [PseudoMetricSpace Y]
    {K : Set X} (compact : IsCompact K)
    (u : ℕ → X → Y) (f : X → Y)
    (point : ∀ x ∈ K, Tendsto (fun n => u n x) atTop (𝓝 (f x)))
    (common : ∀ ε : ℝ, 0 < ε → ∃ δ : ℝ, 0 < δ ∧
      ∀ n, ∀ x ∈ K, ∀ y ∈ K, dist x y < δ → dist (u n x) (u n y) < ε) :
    TendstoUniformlyOn u f atTop K := by
  rw [Metric.tendstoUniformlyOn_iff]
  intro ε hε
  have e : 0 < ε / 3 := by linarith
  obtain ⟨δ, pos, control⟩ := common (ε / 3) e
  obtain ⟨centres, sub, fin, cover⟩ := compact.finite_cover_balls pos
  have anchors : ∀ᶠ n in atTop, ∀ y ∈ centres, dist (u n y) (f y) < ε / 3 := by
    apply fin.eventually_all.mpr
    intro y hy
    exact Metric.tendsto_nhds.mp (point y (sub hy)) _ e
  filter_upwards [anchors] with n good
  intro x hx
  obtain ⟨y, hy, hxy⟩ := mem_iUnion₂.mp (cover hx)
  have near := Metric.mem_ball.mp hxy
  have lim : dist (f x) (f y) ≤ ε / 3 :=
    le_of_tendsto ((point x hx).dist (point y (sub hy))) (Eventually.of_forall
      (fun m => (control m x hx y (sub hy) near).le))
  have step := control n x hx y (sub hy) near
  have mid := good y hy
  rw [dist_comm (u n x) (u n y)] at step
  rw [dist_comm (u n y) (f y)] at mid
  linarith only [dist_triangle4 (f x) (f y) (u n y) (u n x), lim, mid, step]

#check compactUniform
#print axioms compactUniform
end ArisAnalysis

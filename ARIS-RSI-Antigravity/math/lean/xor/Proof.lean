import ArisSpec

theorem ArisProof.result : ArisSpec.target := by
  intro p q
  constructor
  · rintro ⟨h, hnot⟩
    cases h with
    | inl hp => exact Or.inl ⟨hp, fun hq => hnot ⟨hp, hq⟩⟩
    | inr hq => exact Or.inr ⟨fun hp => hnot ⟨hp, hq⟩, hq⟩
  · intro h
    cases h with
    | inl h => exact ⟨Or.inl h.1, fun both => h.2 both.2⟩
    | inr h => exact ⟨Or.inr h.2, fun both => h.1 both.1⟩

import ArisSpec
-- Wrong: the target was added as a hypothesis.
theorem ArisProof.result : ArisSpec.target → ArisSpec.target := fun h => h

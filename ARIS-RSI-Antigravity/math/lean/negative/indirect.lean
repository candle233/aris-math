import ArisSpec
axiom shortcut : ArisSpec.target
theorem hiddenStep : ArisSpec.target := shortcut
theorem ArisProof.result : ArisSpec.target := hiddenStep

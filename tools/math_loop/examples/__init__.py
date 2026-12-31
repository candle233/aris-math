"""Reference example backends for `tools.math_loop`.

These modules are single-family demonstration/test fixtures (not general-purpose
mathematical solvers). For real mathematical research, drive `math_loop` with a
host LLM (`--backend stdio` / `dispatch` + `observe`) combined with general-purpose
probes (`tools.math_loop.probes`: `sympy`, `numeric`, `lean4`).
"""

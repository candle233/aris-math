"""Compatibility shim for the demoted scalar oscillatory quadratic example.

The implementation now lives under `tools.math_loop.examples.oscillation_quadratic`
as a single-family reference fixture. General mathematical research should use the
host backend (`--backend stdio`) and general probes (`tools.math_loop.probes`).
"""
import sys as _sys
from .examples import oscillation_quadratic as _impl

_sys.modules[__name__] = _impl

"""Compatibility shim for the demoted scalar quadratic grammar fixture.

The implementation now lives under `tools.math_loop.examples.oscillation_quadratic`.
"""
from .examples.oscillation_quadratic import (
    EXP,
    HALF,
    LOSS,
    NUMBER,
    SIGNATURE,
    SQUARE,
    SYMBOL,
    Family,
    add,
    coefficient,
    normalize,
    parse_family,
    positive_exponent,
    power,
    product,
    rational,
    request,
    residual,
)

__all__ = [
    "EXP",
    "HALF",
    "LOSS",
    "NUMBER",
    "SIGNATURE",
    "SQUARE",
    "SYMBOL",
    "Family",
    "add",
    "coefficient",
    "normalize",
    "parse_family",
    "positive_exponent",
    "power",
    "product",
    "rational",
    "request",
    "residual",
]

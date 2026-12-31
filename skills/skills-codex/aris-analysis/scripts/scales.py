"""Exact powers for three explicit families. No claim about arbitrary input functions."""
import argparse
from fractions import Fraction
import json


def positive(s):
    try:
        if len(s) > 32 or any(c not in "0123456789./" for c in s):
            raise ValueError()
        q = Fraction(s)
        if q <= 0:
            raise ValueError()
        return q
    except (ValueError, ZeroDivisionError):
        raise argparse.ArgumentTypeError("use a positive integer, decimal, or fraction such as 3/2")


def power(q):
    return {"exponent": str(q), "limit": "zero" if q < 0 else "one" if q == 0 else "+infinity"}


def describe(family, a, b, p=None):
    result = {"family": family, "a": str(a), "b": str(b),
              "index": "positive integer n tending to infinity",
              "units": "each reported quantity equals n raised to its exponent",
              "proof_verdict": None}
    if family == "oscillation":
        result.update(domain="R", formula="n^(-a) sin(n^b x)", sup_norm=power(-a),
                      derivative_at_zero=power(b-a), derivative_sup_norm=power(b-a))
        return result
    if family == "spike":
        result.update(domain="[0,1], Lebesgue", formula="n^a 1_(0,n^(-b))",
                      pointwise_limit=0)
        height, width = a, -b
    else:
        result.update(domain="[0,+infinity), Lebesgue", formula="n^(-a) 1_[0,n^b]",
                      pointwise_limit=0)
        height, width = -a, b
    result.update(p=str(p), support_measure=power(width), integral=power(height+width),
                  sup_norm=power(height), lp_norm=power(height+(0 if p == "inf" else width/p)))
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("family", choices=("oscillation", "spike", "escape"))
    ap.add_argument("a", type=positive, help="positive amplitude exponent")
    ap.add_argument("b", type=positive, help="positive frequency or support exponent")
    ap.add_argument("--p", help="Lebesgue exponent at least 1, or inf (default 1)")
    args = ap.parse_args()
    if args.family == "oscillation" and args.p is not None:
        ap.error("--p applies to spike and escape only")
    try:
        p = "inf" if args.p == "inf" else positive("1" if args.p is None else args.p)
    except argparse.ArgumentTypeError as exc:
        ap.error(str(exc))
    if p != "inf" and p < 1:
        ap.error("p must be at least 1")
    print(json.dumps(describe(args.family, args.a, args.b, p), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

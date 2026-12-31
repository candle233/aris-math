"""A deliberately small grammar for scalar quadratic losses, never Python eval."""
from dataclasses import dataclass, replace
from fractions import Fraction
import re


def power(base, exponent):
    exponent = str(exponent)
    if exponent == "1":
        return base
    if exponent == "0":
        return "1"
    return f"{base}^{exponent}" if exponent.isalnum() else f"{base}^({exponent})"


def product(coefficient, term):
    if not coefficient:
        return "0"
    if term == "1":
        return str(coefficient)
    if abs(coefficient) == 1:
        return ("-" if coefficient < 0 else "") + term
    return f"{coefficient}*{term}"


def add(first, second):
    if first == "0":
        return second
    return first + ("" if second.startswith("-") else "+") + second


def rational(symbol):
    return not symbol.isalpha()


@dataclass(frozen=True)
class Family:
    """J_h(u,x) = (u - m*x - c*h^a*f(x/h^b))^2/2."""

    loss: str = "J"
    u: str = "u"
    x: str = "theta"
    a: str = "1"
    b: str = "1"
    slope: str = "0"
    scale: str = "1"
    wave: str = "sin"
    w: str = ""
    degree: int = 1
    multiplier: str = "1"

    @property
    def center(self):
        amplitude = product(Fraction(self.scale), power("h", self.a))
        return add(product(Fraction(self.slope), self.x), f"{amplitude}*{self.wave}({self.phase})")

    @property
    def phase(self):
        return f"{self.x}/{power('h', self.b)}"

    @property
    def formula(self):
        return f"{self.loss}_h({self.u},{self.x})=({residual(self)})^2/2"

    @property
    def mapping(self):
        return product(Fraction(self.multiplier), power(self.w, self.degree))

    @property
    def assumptions(self):
        conditions = ["0<h<=1, h -> 0+", f"{self.u},{self.x} in R"]
        symbols = sorted({s for s in (self.a, self.b) if not rational(s)})
        conditions.extend(f"{s}>0" for s in symbols)
        if self.w:
            conditions.append(f"{self.w} in R, {self.x}({self.w})={self.mapping}")
        return conditions

    def at(self, a, b):
        return replace(self, a=str(a), b=str(b))


def residual(family):
    diff = family.u
    if Fraction(family.slope):
        diff = add(diff, product(-Fraction(family.slope), family.x))
    amplitude = product(-Fraction(family.scale), power("h", family.a))
    return add(diff, f"{amplitude}*{family.wave}({family.phase})")


def normalize(question):
    q = re.sub(r"\\(?:left|right|bigg?|Bigg?|quad|qquad|cdot|,|;|!|\s)", "", question)
    q = re.sub(r"\\(?:t|d)?frac(?:\{1\}\{2\}|12)", "1/2", q)
    q = re.sub(r"\\(?:t|d)?frac\{(\d+)\}\{(\d+)\}", r"\1/\2", q)
    q = re.sub(r"\\mathbb\s*\{?R\}?", "R", q)
    q = re.sub(r"\\leq?", "<=", q)
    q = re.sub(r"\\in(?=\s*(?:R|\[|\())", "∈", q)
    q = re.sub(r"\bin\s+R\b", "∈R", q)
    q = re.sub(r"\^\{([^{}]+)\}", r"^(\1)", q)
    q = q.translate(str.maketrans({"−": "-", "≤": "<=", "²": "^2", "³": "^3",
                                  "θ": "theta", "α": "alpha", "β": "beta",
                                  "ℝ": "R", "，": ",", "。": ".", "、": ","}))
    return re.sub(r"[\s*$\\]", "", q)


# The grammar has no general expression evaluation. All numbers are exact and bounded.
SYMBOL = r"(?:theta|alpha|beta|gamma|phi|eta|[a-z])"
NUMBER = r"(?:\d{1,12}(?:/\d{1,12}|\.\d{1,12})?)"
EXP = rf"(?:{SYMBOL}|{NUMBER})"
SIGNATURE = rf"(?P<loss>[A-Z])_h\((?P<u>{SYMBOL}),(?P<x>{SYMBOL})\)="
HALF = r"(?:1/2|\(1/2\))"
SQUARE = r"\^(?:2|\(2\))"
LOSS = re.compile(
    SIGNATURE + rf"(?P<half>{HALF})?\((?P=u)"
    rf"(?:(?P<m>[+-]{NUMBER}|[+-])(?P=x))?"
    rf"(?P<c>[+-]{NUMBER}|[+-])h(?:\^(?P<a>{EXP}|\({EXP}\)))?"
    rf"(?P<wave>sin|cos)\((?P=x)/h(?:\^(?P<b>{EXP}|\({EXP}\)))?\)"
    rf"\){SQUARE}(?(half)|/2)(?![a-zA-Z+\-*/^0-9_(]|\.\d)"
)


def coefficient(value):
    return Fraction(value + "1" if value in ("+", "-") else value)


def positive_exponent(raw, q):
    if raw and "/" in raw and not raw.startswith("("):
        raise ValueError("parenthesize fractional powers, for example h^(3/2)")
    s = (raw or "1").strip("()")
    if not rational(s):
        match = re.search(rf"(?<![a-z]){s}=({NUMBER})(?![a-z0-9/])", q)
        if not match:
            if not re.search(rf"(?<![a-z]){s}(?:,{SYMBOL})*>0", q):
                raise ValueError("only positive, independent exponents are supported")
            return s
        s = match[1]
    value = Fraction(s)
    if value <= 0:
        raise ValueError("expected positive powers")
    return str(value)


def parse_family(question):
    q = normalize(question)
    parts = list(LOSS.finditer(q))
    if len(parts) != 1 or len(re.findall(SIGNATURE, q)) != 1:
        raise ValueError("expected one scalar squared loss")
    args = parts[0].groupdict()
    f = Family(loss=args["loss"], u=args["u"], x=args["x"],
               a=positive_exponent(args["a"], q), b=positive_exponent(args["b"], q),
               slope=str(-coefficient(args["m"])) if args["m"] else "0",
               scale=str(-coefficient(args["c"])), wave=args["wave"])
    if (not Fraction(f.scale) or len({f.x, f.u, "h"}) != 3
            or {f.a, f.b}.intersection({f.x, f.u, "h"})):
        raise ValueError("invalid coefficients or variables")
    domain = rf"(?:{f.x},{f.u}|{f.u},{f.x})∈R(?![\^_+])"
    if not re.search(domain, q) or not re.search(r"(?<!\d)0<h<=1(?!\d|\.\d)", q):
        raise ValueError("expected real scalar variables and 0<h<=1")
    # Do not erase extra inequalities or equalities when extracting powers.
    rest = q.replace("0<h<=1", "").replace("h->0+", "")
    mappings = list(re.finditer(rf"{f.x}\(({SYMBOL})\)=", q))
    if len(mappings) > 1:
        raise ValueError("expected at most one pullback")
    variables = {f.x, f.u, "h"}
    if mappings:
        variables.add(mappings[0][1])
    # Redundant positive constants are harmless after specializing the powers.
    positives = rf"(?<![a-z])({SYMBOL}(?:,{SYMBOL})*)>0(?![0-9]|\.[0-9])"
    for constants in re.findall(positives, rest):
        if variables.intersection(constants.split(",")):
            raise ValueError("positive domain restriction on a variable")
    rest = re.sub(positives, "", rest)
    for s in sorted({v.strip("()") for v in (args["a"], args["b"]) if v}):
        if rational(s):
            continue
        values = re.findall(rf"{s}=({NUMBER})(?![a-z0-9/])", rest)
        if len(values) > 1 or any(Fraction(v) <= 0 for v in values):
            raise ValueError("ambiguous power assignments")
        rest = re.sub(rf"{s}={NUMBER}(?![a-z0-9/])", "", rest)
    if re.search(r"[<>≤≥≠]|[a-z]=", rest):
        raise ValueError("extra constraints require a host review")
    # A second objective, when stated, must agree with the unperturbed center.
    limit = f"{f.loss}({f.u},{f.x})="
    if limit in q:
        base = add(f.u, product(-Fraction(f.slope), f.x)) if Fraction(f.slope) else f.u
        square = rf"\({re.escape(base)}\){SQUARE}"
        if not re.match(rf"(?:{HALF}{square}|{square}/2)(?![a-zA-Z+\-*/^0-9_(]|\.\d)", q.split(limit, 1)[1]):
            raise ValueError("incompatible limit problem")
    if mappings:
        mapping = mappings[0]
        w = mapping[1]
        if w in (f.x, f.u, "h", f.a, f.b):
            raise ValueError("expected a separate training parameter")
        term = re.match(rf"([+-]?{NUMBER}|[+-]?){w}(?:\^(\d{{1,3}}|\(\d{{1,3}}\)))?"
                        rf"(?![a-zA-Z0-9+\-*/^_(]|\.\d)", q[mapping.end():])
        if not term:
            raise ValueError("expected a nonzero scalar multiple of a positive power")
        f = replace(f, w=w, multiplier=str(coefficient(term[1] or "+")),
                    degree=int((term[2] or "1").strip("()")))
        if not Fraction(f.multiplier) or not f.degree:
            raise ValueError("constant map")
    return f


def request(question):
    """Recognize a narrow language. A missing condition never broadens the problem."""
    lower = question.lower()
    differentiated = r"导数|derivative"
    unsupported = (r"等度连续|等度光滑|equicontinu|lipschitz|几乎处处|almost everywhere|"
                   r"[二三高]阶导数|(?:second|higher)(?:[- ]order)? derivatives?|"
                   r"(?:不|非|未)(?:能保证|一致|蕴含|收敛)|(?:lack of|without|not|no)\s+uniform")
    if (not re.search(differentiated, lower) or not re.search(r"收敛|conver", lower)
            or re.search(unsupported, lower)):
        raise ValueError("expected a first derivative convergence question")
    arrow = re.search(r"蕴含|保证|推出|imply|implies|guarantee", lower)
    if arrow:
        before, after = lower[:arrow.start()], lower[arrow.end():]
        if (not re.search(r"一致强凸|strong(?:ly)?\s+convex", before)
                or not re.search(r"一致收敛|uniform(?:ly)?\s+conver", before)
                or not re.search(r"最优解|解映射|最小点|minimi[sz]er", before)
                or not re.search(differentiated, after)):
            raise ValueError("unrecognized hypotheses or implication direction")
    if re.search(r"_\s*h\b|_\s*h\(", question):
        f = parse_family(question)
        return ("implication" if arrow else "criterion"), f
    if arrow and not re.search(r"[<>=∈]|(sin|cos|tan)\s*\(", lower):
        return "abstract", Family()
    raise ValueError("unsupported mathematical scope")

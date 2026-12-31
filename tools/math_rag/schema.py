"""Canonical schema, normalization, bilingual math concepts, and formula/assumption extractors."""

from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass, field
from typing import Any

SCHEMA_VERSION = 2
PARSER_VERSION = "2"
STORE_ROLE = "external_math_rag"

OBJECT_TYPES: tuple[str, ...] = (
    "definition",
    "assumption",
    "lemma",
    "theorem",
    "proposition",
    "corollary",
    "proof",
    "remark",
    "example",
    "counterexample",
    "section",
)

# Mutually exclusive mathematical domain/condition pairs used by assumption compatibility checks.
EXCLUSIVE_PREDICATE_PAIRS: tuple[tuple[str, str], ...] = (
    ("discrete_time", "continuous_time"),
    ("bounded_stopping_time", "unbounded_stopping_time"),
    ("finite_dimensional", "infinite_dimensional"),
    ("convex", "nonconvex"),
    ("zero_transaction_cost", "nonzero_transaction_cost"),
    ("complete_market", "incomplete_market"),
    ("martingale", "strict_local_martingale"),
    ("finite_horizon", "infinite_horizon"),
)

# Bilingual math concept lexicon: maps Chinese/English variants to canonical English tokens.
# Used for cross-language search (e.g., Chinese query -> English textbooks / LaTeX theorems).
BILINGUAL_CONCEPTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("optional stopping theorem", ("可选停时定理", "停时定理", "doob optional stopping", "optional sampling")),
    ("stopping time", ("停时", "随机停时", "stopping-time")),
    ("bounded stopping time", ("有界停时", "bounded stopping")),
    ("unbounded stopping time", ("无界停时", "unbounded stopping")),
    ("martingale", ("鞅", "真鞅", "true martingale")),
    ("local martingale", ("局部鞅", "local-martingale")),
    ("submartingale", ("下鞅", "次鞅")),
    ("supermartingale", ("上鞅", "超鞅")),
    ("uniformly integrable", ("一致可积", "uniform integrability", "一致可积性")),
    ("integrable", ("可积", "可积性", "integrability")),
    ("discrete time", ("离散时间", "discrete-time")),
    ("continuous time", ("连续时间", "continuous-time")),
    ("filtration", ("滤过", "信息流", "信息集", "sigma-algebra", "sigma algebra")),
    ("adapted", ("适应过程", "适应性", "adapted process")),
    ("predictable", ("可预测", "可预测过程", "previsible")),
    ("measurable", ("可测", "可测性", "measurability")),
    ("girsanov", ("吉尔萨诺夫", "测度变换", "换测度", "change of measure", "radon-nikodym", "拉东-尼科迪姆")),
    ("novikov", ("诺维科夫", "novikov condition")),
    ("ito", ("伊藤", "ito formula", "ito lemma", "伊藤公式", "伊藤引理")),
    ("stochastic integral", ("随机积分", "ito integral")),
    ("stochastic control", ("随机控制", "最优随机控制", "hjb", "hamilton-jacobi-bellman")),
    ("viscosity solution", ("粘性解", "黏性解")),
    ("optimal stopping", ("最优停止", "最优停时")),
    ("no arbitrage", ("无套利", "无免费午餐", "nflvr", "ftap", "资产定价基本定理")),
    ("admissible", ("可容许", "可容许策略", "策略可行性", "admissibility")),
    ("self financing", ("自融资", "self-financing")),
    ("transaction cost", ("交易成本", "交易费用", "friction")),
    ("equilibrium", ("均衡", "市场均衡", "market clearing", "市场出清")),
    ("portfolio optimization", ("投资组合优化", "组合优化", "merton")),
    ("optimal execution", ("最优执行", "市场冲击", "market impact", "almgren-chriss")),
    ("mean field game", ("均值场博弈", "平均场博弈", "mfg")),
    ("hawkes process", ("霍克斯过程", "点过程", "point process")),
    ("convex optimization", ("凸优化", "凸分析", "convex analysis", "convex")),
    ("strongly convex", ("强凸", "strong convexity")),
    ("strictly convex", ("严格凸", "strict convexity")),
    ("duality", ("对偶", "对偶理论", "强对偶", "弱对偶", "strong duality", "weak duality", "lagrangian", "拉格朗日")),
    ("kkt", ("kkt条件", "最优性条件", "karush-kuhn-tucker", "complementary slackness", "互补松弛")),
    ("constraint qualification", ("约束资格", "slater", "licq", "mfcq", "斯莱特")),
    ("sensitivity analysis", ("灵敏度", "灵敏度分析", "隐式微分", "implicit differentiation", "implicit function")),
    ("differentiable optimization", ("可微优化", "可微优化层", "optimization layer")),
    ("discretization", ("离散化", "离散误差", "有限元", "稳定性", "lifting", "restriction")),
    ("variational analysis", ("变分分析", "变分不等式", "subdifferential", "次微分")),
    ("infinite dimensional", ("无限维", "函数空间", "banach", "hilbert", "巴拿赫", "希尔伯特", "sobolev")),
    ("finite dimensional", ("有限维", "欧氏空间")),
    ("compactness", ("紧性", "紧致", "弱紧", "weak compactness", "banach-alaoglu", "arzela-ascoli")),
    ("weak convergence", ("弱收敛", "弱星收敛", "weak-*")),
    ("uniform convergence", ("一致收敛", "uniformly convergent", "一致估计")),
    ("pointwise convergence", ("逐点收敛", "点态收敛")),
    ("dominated convergence", ("控制收敛", "控制收敛定理", "dct", "lebesgue dominated")),
    ("monotone convergence", ("单调收敛", "单调收敛定理", "mct")),
    ("fatou", ("法图引理", "fatou lemma")),
    ("counterexample", ("反例", "证伪")),
    ("convergence rate", ("收敛速度", "收敛率", "复杂度", "complexity")),
    ("lipschitz", ("利普希茨", "lipschitz continuous")),
    ("operator norm", ("算子范数", "有界线性算子", "bounded linear operator")),
)

# Canonical predicate detection patterns for assumption extraction and compatibility checking.
PREDICATE_PATTERNS: tuple[tuple[str, str], ...] = (
    ("discrete_time", r"\bdiscrete[- ]time\b|\bn\s*=\s*0,\s*1|\b\{0,\s*1,|\bn\s*\\in\s*\\mathbb\{N\}|\b离散时间\b"),
    ("continuous_time", r"\bcontinuous[- ]time\b|\bt\s*\\in\s*\[0|\bt\s*\\ge\s*0|\bt\s*>=\s*0|\b连续时间\b"),
    ("unbounded_stopping_time", r"\bunbounded\s+stopping\s+time|\b无界停时\b"),
    ("bounded_stopping_time", r"\bbounded\s+stopping\s+time|\b(?:stopping\s+time\s+)?(?:\\tau|tau)\s*(?:\\le|<=)\s*[A-ZKNM]\b|\b(?:\\tau|tau)\s+is\s+bounded|\b有界停时\b"),
    ("stopping_time", r"\bstopping\s+time|\b停时\b"),
    ("uniformly_integrable", r"\buniformly\s+integrable|\buniform\s+integrability|\b一致可积"),
    ("strict_local_martingale", r"\bstrict\s+local[- ]martingale\b|严格局部鞅"),
    ("local_martingale", r"\blocal[- ]martingale\b|局部鞅"),
    ("submartingale", r"\bsubmartingale|\b下鞅\b|\b次鞅\b"),
    ("supermartingale", r"\bsupermartingale|\b上鞅\b|\b超鞅\b"),
    ("martingale", r"(?<!local )(?<!sub)(?<!super)\bmartingale\b|(?<!局部)(?<!下)(?<!上)(?<!次)(?<!超)鞅"),
    ("integrable", r"\bintegrable\b|L\^1|E\[\|?[^]]+\|?\]\s*<\s*(?:\\infty|∞)|\b可积"),
    ("filtration", r"\bfiltration\b|\bfiltered\s+probability|\b滤过\b|\b信息流\b"),
    ("adapted", r"\badapted\b|\b适应"),
    ("predictable", r"\bpredictable\b|\bprevisible\b|\b可预测"),
    ("novikov_condition", r"\bnovikov\b|\b诺维科夫"),
    ("girsanov_condition", r"\bgirsanov\b|\b测度变换\b|\b换测度\b"),
    ("strongly_convex", r"\bstrongly\s+convex\b|\bstrong\s+convexity\b|强凸"),
    ("strictly_convex", r"\bstrictly\s+convex\b|\bstrict\s+convexity\b|严格凸"),
    ("nonconvex", r"\bnon[- ]?convex|非凸"),
    ("convex", r"(?<!non)(?<!non-)(?<!non )\bconvex(?:ity)?\b|(?<!非)凸"),
    ("slater_cq", r"\bslater(?:'s)?\s+(?:condition|constraint\s+qualification)|\b斯莱特"),
    ("licq", r"\blicq\b|\blinear\s+independence\s+constraint\s+qualification"),
    ("differentiable", r"\b(?:continuously\s+)?differentiable\b|\bC\^[12]\b|\bFr[eé]chet\s+differentiable|\b可微"),
    ("lipschitz", r"\blipschitz\b|\b利普希茨"),
    ("compact", r"\bcompact(?:ness)?\b|\b紧致|\b紧性"),
    ("banach_space", r"\bbanach\s+space|\b巴拿赫空间"),
    ("hilbert_space", r"\bhilbert\s+space|\b希尔伯特空间"),
    ("infinite_dimensional", r"\binfinite[- ]dimensional\b|\b无限维"),
    ("finite_dimensional", r"\bfinite[- ]dimensional\b|\\mathbb\{R\}\^n|\b有限维"),
    ("bounded_linear_operator", r"\bbounded\s+linear\s+(?:operator|isomorphism)|\b有界线性"),
    ("uniform_stability", r"\buniform(?:ly)?\s+stab(?:le|ility)|\b一致稳定"),
    ("uniform_convergence", r"\buniform(?:ly)?\s+converg(?:e|es|ence|ent)\b|\bconverge[sd]?(?:\s+to\s+(?:\$[^$\n]+\$|\w+))?\s+uniformly\b|一致收敛"),
    ("pointwise_convergence", r"\bpointwise\s+converg(?:e|es|ence|ent)\b|\bconverge[sd]?(?:\s+to\s+(?:\$[^$\n]+\$|\w+))?\s+pointwise\b|逐点收敛|点态收敛"),
    ("self_financing", r"\bself[- ]financing\b|\b自融资"),
    ("admissible_strategy", r"\badmissible\b|\b可容许"),
    ("no_arbitrage", r"\bno[- ]arbitrage\b|\bnflvr\b|\b无套利"),
    ("zero_transaction_cost", r"\b(?:zero|no|without)\s+transaction\s+cost|\bfrictionless\b|\b无交易成本|\b零交易费"),
    ("nonzero_transaction_cost", r"\b(?:proportional|fixed|nonzero|positive)\s+transaction\s+cost|\bwith\s+transaction\s+cost|\b交易成本"),
    ("complete_market", r"\bcomplete\s+market|\b完备市场"),
    ("incomplete_market", r"\bincomplete\s+market|\b不完备市场"),
    ("finite_horizon", r"\bfinite\s+horizon|\b有限时域"),
    ("infinite_horizon", r"\binfinite\s+horizon|\b无限时域"),
)


class StoreSeparationError(RuntimeError):
    """Raised when attempting to open an internal research-memory DB as an external RAG store."""


@dataclass
class DocumentRecord:
    doc_id: str
    source_type: str  # latex | pdf | markdown | mineru | docling
    source_path: str
    sha256: str
    title: str
    authors: list[str] = field(default_factory=list)
    year: int | None = None
    edition: str | None = None
    domains: list[str] = field(default_factory=list)
    page_count: int = 0
    pages_parsed: int = 0
    truncated: bool = False
    parser_used: str = ""
    revision: int = 1


@dataclass
class PageRecord:
    pdf_page: int
    printed_page: str | None
    text: str
    sha256: str


@dataclass
class MathObjectRecord:
    id: str
    doc_id: str
    obj_type: str
    title: str = ""
    number: str | None = None
    label: str | None = None
    chapter: str | None = None
    domains: list[str] = field(default_factory=list)
    pdf_page: int | None = None
    pdf_page_end: int | None = None
    printed_page: str | None = None
    line_start: int | None = None
    line_end: int | None = None
    original_text: str = ""
    latex_text: str = ""
    normalized_text: str = ""
    assumptions: list[str] = field(default_factory=list)
    predicates: list[str] = field(default_factory=list)
    conditions: list[dict[str, Any]] = field(default_factory=list)
    conclusions: list[str] = field(default_factory=list)
    quantifiers: list[str] = field(default_factory=list)
    formula_tokens: list[str] = field(default_factory=list)
    dependencies: list[str] = field(default_factory=list)
    proof_refs: list[str] = field(default_factory=list)
    counterexample_refs: list[str] = field(default_factory=list)
    verification: dict[str, bool] = field(
        default_factory=lambda: {
            "extraction_reviewed": False,
            "source_checked": False,
            "applicability_checked": False,
            "lean_verified": False,
        }
    )


@dataclass
class EdgeRecord:
    src_id: str
    dst_id: str
    edge_type: str
    note: str = ""


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def normalize_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def normalize_statement(text: str) -> str:
    """Produce readable plain/normalized text for indexing while preserving math semantics."""
    s = text or ""
    s = re.sub(r"\\label\{[^}]*\}", "", s)
    s = re.sub(r"\\(?:emph|textbf|textit|mathrm|mathbf|mathcal|mathbb)\{([^}]*)\}", r"\1", s)
    s = re.sub(r"\\(?:ref|eqref|cref|Cref|autoref)\{([^}]*)\}", r"[\1]", s)
    s = s.replace("\u00a0", " ")
    return normalize_whitespace(s)


def extract_quantifiers(text: str) -> list[str]:
    """Extract ordered quantifier skeleton (e.g. ['forall', 'exists'] vs ['exists', 'forall'])."""
    s = text or ""
    token_re = re.compile(
        r"(?P<exists_unique>\\exists\s*!|∃!|there\s+exists\s+a\s+unique|存在唯一)"
        r"|(?P<forall>\\forall|∀|\bfor\s+(?:all|every|each|any)\b|对(?:所有|任意|每个))"
        r"|(?P<exists>\\exists|∃|\bthere\s+exists?\b|\bfor\s+some\b|存在)",
        re.IGNORECASE,
    )
    seq: list[str] = []
    for m in token_re.finditer(s):
        kind = m.lastgroup
        if kind:
            seq.append(kind)
    return seq[:16]


def extract_formula_segments(text: str) -> list[str]:
    """Extract inline and display LaTeX/math segments from text."""
    s = text or ""
    segments: list[str] = []
    patterns = (
        r"\$\$(.+?)\$\$",
        r"\\\[(.+?)\\\]",
        r"\\begin\{(?:equation|align|gather|multline)\*?\}(.+?)\\end\{(?:equation|align|gather|multline)\*?\}",
        r"(?<!\$)\$(?!\$)(.+?)(?<!\$)\$(?!\$)",
        r"\\\((.+?)\\\)",
    )
    for pat in patterns:
        for m in re.finditer(pat, s, re.DOTALL):
            seg = normalize_whitespace(m.group(1))
            if seg:
                segments.append(seg)
    return segments


def extract_formula_tokens(text: str) -> list[str]:
    """Canonicalize math notation into variable-renaming-invariant structural tokens."""
    segments = extract_formula_segments(text)
    raw = " ".join(segments) if segments else (text or "")
    if not raw.strip():
        return []
    tokens: list[str] = []
    rules: tuple[tuple[str, str], ...] = (
        ("expectation", r"\\mathbb\{E\}|\\mathbf\{E\}|\\operatorname\{E\}|\bE\s*\["),
        ("cond_expectation", r"(?:\\mathbb\{E\}|\\mathbf\{E\}|\bE)\s*\[[^\]]*(?:\||\\mid)[^\]]*\]"),
        ("probability", r"\\mathbb\{P\}|\\mathbf\{P\}|\bP\s*\("),
        ("stopping_time_sym", r"\\tau\b|M_\\tau|M_\{\\tau\}|X_\\tau|S_\\tau"),
        ("norm", r"\\\|[^|]+\\\||\\norm\b|\|\|"),
        ("abs", r"\\lvert|\\rvert|\|[^|\s]+\|"),
        ("inner_product", r"\\langle|\\rangle"),
        ("forall", r"\\forall|∀"),
        ("exists", r"\\exists|∃"),
        ("le", r"\\le\b|\\leq\b|<=|≤"),
        ("ge", r"\\ge\b|\\geq\b|>=|≥"),
        ("eq", r"(?<![<>!=])=(?!=)"),
        ("sum", r"\\sum\b|∑"),
        ("integral", r"\\int\b|∫"),
        ("gradient", r"\\nabla\b|∇"),
        ("partial", r"\\partial\b|∂"),
        ("inf", r"\\inf\b"),
        ("sup", r"\\sup\b"),
        ("min", r"\\min\b|\\argmin\b"),
        ("max", r"\\max\b|\\argmax\b"),
        ("limit", r"\\lim\b|\\to\b|→"),
        ("inverse", r"\^\{\s*-1\s*\}|\^-1"),
        ("transpose", r"\^\{\s*\\top\s*\}|\^\top|\^T\b"),
        ("fraction", r"\\frac\b"),
        ("filtration_sym", r"\\mathcal\{F\}|\\mathscr\{F\}|F_t|F_n|F_0"),
        ("measure_sym", r"\\mathbb\{Q\}|\\frac\{dQ\}\{dP\}|d\\mathbb\{Q\}/d\\mathbb\{P\}"),
        ("real_space", r"\\mathbb\{R\}|ℝ"),
        ("subdifferential", r"\\partial\s*[fgFG]\b"),
        ("lagrangian_sym", r"\\mathcal\{L\}\b|\bL\s*\([^)]*\\lambda"),
    )
    for tok, pat in rules:
        if re.search(pat, raw):
            tokens.append(tok)
    # Include normalized LaTeX command names (excluding formatting macros)
    ignore_cmds = {
        "left", "right", "bigl", "bigr", "Bigl", "Bigr", "text", "mathrm", "mathbf",
        "mathbb", "mathcal", "mathscr", "quad", "qquad", "displaystyle", "label",
        "ref", "eqref", "cdot", "dots", "ldots", "cdots", "begin", "end",
    }
    for cmd in re.findall(r"\\([A-Za-z]{2,})", raw):
        if cmd not in ignore_cmds:
            t = f"cmd:{cmd.lower()}"
            if t not in tokens:
                tokens.append(t)
    # Order-preserving dedup
    seen: set[str] = set()
    out: list[str] = []
    for t in tokens:
        if t not in seen:
            seen.add(t)
            out.append(t)
    return out


def _predicate_spans(text: str) -> list[tuple[int, int, str]]:
    """Keep the most specific match, e.g. 'not strongly convex' is not 'not convex'."""
    matches = sorted(
        (m.start(), -m.end(), pred)
        for pred, pattern in PREDICATE_PATTERNS
        for m in re.finditer(pattern, text, re.IGNORECASE)
    )
    out: list[tuple[int, int, str]] = []
    for start, neg_end, pred in matches:
        if not out or start >= out[-1][1]:
            out.append((start, -neg_end, pred))
    return out


def condition_name(condition: dict[str, Any]) -> str:
    return ("not_" if condition["polarity"] == "negative" else "") + condition["predicate"]


_PREMISE = re.compile(
    r"^(?:let|suppose|assume|given|under|if|for\s+any|consider|provided|whenever)\b|^(?:设|假设|令|若|给定)",
    re.I,
)
_CONCLUSION = re.compile(
    r"\b(?:then|hence|therefore|thus|we\s+have|it\s+holds\s+that|implies(?:\s+that)?)\b"
    r"|则|那么|可得|从而|因此|推出|蕴含|⇒|\\implies\b", re.I,
)
_AMBIGUOUS = re.compile(
    r"\b(?:unless|or|either|iff|neither|may|might|necessarily|without|except|only\s+if|"
    r"if\s+and\s+only\s+if|not\s+only|need\s+not|false\s+that|does\s+not\s+imply)\b|或|未必|不一定|当且仅当", re.I,
)
_NEGATED = re.compile(r"(?:\b(?:not|no|never|isn['’]t|aren['’]t|doesn['’]t)\s+(?:(?:a|an|the)\s+)?|并非|不是|不|非)\s*$", re.I)
_SYMBOL = r"(?:\$[^$\n]+\$|\\\(.+?\\\)|\\[a-zA-Z]+|[a-zA-Z](?:_(?:\{[^}]+\}|\w+))?)(?![a-zA-Z0-9_])"


def _binding(before: str, after: str, pred: str, phrase: str) -> dict[str, str | None]:
    """Recognize a small set of literal symbols. Unknown bindings stay unknown."""
    def symbol(match: re.Match[str] | None) -> str | None:
        if not match:
            return None
        return match.group(1).strip("$").removeprefix(r"\(").removesuffix(r"\)").strip()

    preceding_scope = re.search(rf"在\s*({_SYMBOL})\s*上\s*$", before)
    if preceding_scope:
        before = before[:preceding_scope.start()]
    subject = re.search(
        rf"(?<![a-zA-Z0-9_])({_SYMBOL})\s*(?:(?:is|are|be|was|has|satisfies|does|是|为)\s*)?(?:an?\s+)?$", before, re.I
    )
    subject = subject or re.match(rf"\s+of\s+({_SYMBOL})", after, re.I)
    scope = preceding_scope or re.search(rf"(?:\bon\s+|\bover\s+|在\s*)({_SYMBOL})", after, re.I)
    limit = re.search(rf"(?:\bto\s+|[于到]\s*)({_SYMBOL})", phrase + after, re.I)
    return {
        "subject": symbol(subject), "scope": symbol(scope),
        "limit": symbol(limit) if pred.endswith("_convergence") else None,
    }


def extract_conditions(
    text: str, obj_type: str, *, header_end: int = 0,
) -> tuple[list[str], list[str], list[dict[str, Any]]]:
    """Separate hypotheses from conclusions while retaining offsets in statement.original."""
    if obj_type in ("proof", "remark", "section"):
        return [], [], []
    masked = " " * header_end + text[header_end:]
    masked = re.sub(r"\\label\{[^}]*\}", lambda m: " " * len(m.group()), masked)
    assumptions: list[str] = []
    conclusions: list[str] = []
    conditions: list[dict[str, Any]] = []
    # Never split a decimal or a LaTeX command at its punctuation.
    for sentence in re.finditer(r".+?(?:(?<=[.!?])(?=\s)|(?<=。)|\Z)", masked, re.S):
        phrase = sentence.group()
        connector = _CONCLUSION.search(phrase)
        first = phrase.strip(" \n\r\t>")
        role = "unknown"
        if obj_type == "assumption" or _PREMISE.match(first) or connector:
            role = "premise"
        elif assumptions or conclusions or re.match(r"(?i)^(for (all|every|each)|there exists?)\b", first):
            role = "conclusion"
        split = connector.start() if connector and obj_type != "assumption" else len(phrase)
        for lo, hi, clause_role in ((0, split, role), (split, len(phrase), "conclusion")):
            clause = phrase[lo:hi]
            norm = normalize_statement(clause).strip(" ,;:.，；。>")
            if not norm:
                continue
            if clause_role == "premise":
                assumptions.append(norm)
            elif clause_role == "conclusion":
                conclusions.append(norm)
            ambiguous = bool(_AMBIGUOUS.search(phrase))
            if not connector and re.match(r"(?i)^(if\b|若)", first) and re.search("[,，]", clause):
                ambiguous = True
            for start, end, pred in _predicate_spans(clause):
                before = re.split(r"[,，;；]|\band\b", clause[:start], flags=re.I)[-1]
                after = re.split(r"[,，;；]|\band\b", clause[end:], flags=re.I)[0]
                negation = _NEGATED.search(before)
                offset = sentence.start() + lo
                a = start if not negation else start - (len(before) - negation.start())
                conditions.append({
                    "predicate": pred, "role": clause_role,
                    "polarity": "negative" if negation else "positive",
                    "start": offset + a, "end": offset + end, "text": text[offset + a:offset + end],
                    **_binding(before[:negation.start()] if negation else before, after, pred, clause[start:end]),
                    "ambiguous": ambiguous or clause_role == "unknown"
                    or (not negation and bool(re.search(r"\b(?:not|never)\b|未|不", before, re.I))),
                })
    return assumptions, conclusions, conditions


def extract_predicates(text: str) -> list[str]:
    """Flat signed predicates of a clause explicitly supplied as an assumption."""
    _, _, conditions = extract_conditions(text or "", "assumption")
    return list(dict.fromkeys(condition_name(c) for c in conditions if not c["ambiguous"]))


def extract_assumptions_and_conclusions(text: str, obj_type: str) -> tuple[list[str], list[str]]:
    assumptions, conclusions, _ = extract_conditions(text, obj_type)
    return assumptions, conclusions


def expand_bilingual_terms(text: str) -> list[str]:
    """Return canonical concept phrases triggered by either Chinese or English terms."""
    low = (text or "").lower()
    hits: list[str] = []
    for canonical, aliases in BILINGUAL_CONCEPTS:
        if canonical in low or any(a.lower() in low for a in aliases):
            hits.append(canonical)
            for a in aliases:
                if re.search(r"[\u4e00-\u9fff]", a):
                    hits.append(a)
    # Deduplicate while preserving order
    seen: set[str] = set()
    out: list[str] = []
    for h in hits:
        if h not in seen:
            seen.add(h)
            out.append(h)
    return out


def compute_sparse_vector(text: str, formula_tokens: list[str] | None = None) -> dict[str, float]:
    """Compute a deterministic L2-normalized bilingual + math-token sparse vector.

    Zero external dependencies; supports cross-language retrieval via canonical concept
    expansion + English word tokens + CJK bigrams + formula tokens.
    """
    weights: dict[str, float] = {}

    def add(key: str, w: float) -> None:
        weights[key] = weights.get(key, 0.0) + w

    low = (text or "").lower()
    # 1. Bilingual concept expansions (high weight for cross-language alignment)
    for canonical, aliases in BILINGUAL_CONCEPTS:
        if canonical in low or any(a.lower() in low for a in aliases):
            add(f"c:{canonical}", 3.0)
            for tok in re.findall(r"[a-z0-9]+", canonical):
                if len(tok) >= 2:
                    add(f"w:{tok}", 1.5)

    # 2. English / alphanumeric tokens
    stopwords = {
        "the", "and", "for", "with", "that", "this", "from", "are", "was", "were",
        "have", "has", "been", "being", "such", "into", "then", "than", "let",
        "also", "where", "when", "which", "there", "their", "under", "over",
    }
    for tok in re.findall(r"[a-z][a-z0-9_]{1,}", low):
        if tok not in stopwords:
            add(f"w:{tok}", 1.0)

    # 3. CJK unigrams & bigrams
    for run in re.findall(r"[\u4e00-\u9fff]+", text or ""):
        for i in range(len(run)):
            add(f"zh1:{run[i]}", 0.4)
            if i + 1 < len(run):
                add(f"zh2:{run[i:i+2]}", 1.2)

    # 4. Formula tokens
    for ftok in formula_tokens or extract_formula_tokens(text):
        add(f"f:{ftok}", 1.4)

    # L2 normalize
    norm = math.sqrt(sum(v * v for v in weights.values()))
    if norm <= 0.0:
        return {}
    return {k: round(v / norm, 6) for k, v in weights.items()}


def cosine_similarity(v1: dict[str, float], v2: dict[str, float]) -> float:
    if not v1 or not v2:
        return 0.0
    if len(v1) > len(v2):
        v1, v2 = v2, v1
    return sum(val * v2.get(k, 0.0) for k, val in v1.items())

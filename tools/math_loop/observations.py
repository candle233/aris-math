"""Account for a scientific check independently of its process exit status."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from .journal import decode, digest, require
from .probes import resolve_probe_script
from tools.claim_ledger import routes

POSITIVE = {
    # Legacy / domain-specific checker statuses
    "MODEL_PARSED", "FEASIBLE", "CONDITIONAL_MEANS_COMPUTED", "NO_WITNESS_FOUND",
    "EQUILIBRIUM_CANDIDATE_MATCH", "TIMELINE_CHECKED", "MODEL_SOLVED", "KKT_MATCH",
    "ZERO_GAP", "LIFTED_BOUND_CHECKED", "NO_LOCAL_WITNESS", "PARAMETER_DERIVATIVE",
    # General Probe Protocol v1 statuses (SymPy / Numeric / Lean 4)
    "SYMBOLIC_IDENTITY_HOLDS", "SYMBOLIC_DERIVATIVE_VERIFIED", "SYMBOLIC_LIMIT_VERIFIED",
    "SYMBOLIC_SIMPLIFIED", "SYMBOLIC_LIMIT_COMPUTED", "SYMBOLIC_DERIVATIVE_COMPUTED",
    "NO_COUNTEREXAMPLE_IN_BUDGET", "NUMERIC_BOUND_CONSISTENT", "NUMERIC_KKT_CONSISTENT",
    "LEAN_TYPECHECK_PASSED",
}
NEGATIVE = {
    # Legacy / domain-specific checker statuses
    "INFEASIBLE", "TIMELINE_BLOCKED", "EQUILIBRIUM_MISMATCH", "ARBITRAGE_WITNESS",
    "KKT_MISMATCH", "PRIMAL_INFEASIBLE", "POSITIVE_GAP", "KINK_WITNESS",
    "NONDIFFERENTIABLE", "LOCAL_ANALYSIS_UNRESOLVED",
    # General Probe Protocol v1 statuses (SymPy / Numeric / Lean 4)
    "SYMBOLIC_IDENTITY_FAILED", "SYMBOLIC_DERIVATIVE_MISMATCH", "SYMBOLIC_LIMIT_MISMATCH",
    "SYMBOLIC_COUNTEREXAMPLE_FOUND",
    "COUNTEREXAMPLE_WITNESS_FOUND", "NUMERIC_BOUND_VIOLATED", "NUMERIC_KKT_VIOLATED",
    "NUMERIC_INSTABILITY_WITNESS",
    "LEAN_TYPECHECK_FAILED", "LEAN_SORRY_DETECTED", "LEAN_DISALLOWED_AXIOM",
}


UNRESOLVED = {"SYMBOLIC_DOMAIN_UNRESOLVED", "SYMBOLIC_LIMIT_UNRESOLVED"}


def classify(returncode, stdout, **expected):
    """Parse an untrusted checker result. A valid negative is a successful check."""
    result = {"classification": "execution_failure", "tool_status": "failure",
              "returncode": returncode, "proof_verdict": None}
    try:
        require(type(returncode) is int and returncode in (0, 1, 2), "unexpected exit")
        row = decode(stdout)
        require(isinstance(row, dict) and row["proof_verdict"] is None, "invalid checker authority")
        status = row["status"]
        if returncode == 2:
            require(status == "INPUT_ERROR" and isinstance(row["reason"], str) and row["reason"].strip(),
                    "not a typed input error")
            return dict(result, classification="input_invalid", status=status, reason=row["reason"])
        require(status in (NEGATIVE if returncode else POSITIVE | UNRESOLVED), "exit and report disagree")
        require(row["semantic_review"] == "PENDING" and isinstance(row["action"], str) and row["action"].strip(),
                "missing action or review state")
        require(all(routes.ID.fullmatch(row[k]) for k in ("goal", "context")), "unversioned check")
        require(all(re.fullmatch("[a-f0-9]{64}", row[k]) for k in ("input_sha256", "script_sha256")),
                "invalid source hashes")
        details = row.get("details", row.get("detail"))
        require(isinstance(details, dict) and details, "missing evidence")
        require(all(row[k] == value for k, value in expected.items()), "different task, source or input")
        classification = "negative_finding" if returncode else "check_completed"
        return dict(result, classification="gap" if status in UNRESOLVED else classification,
                    tool_status="success", status=status, report=row)
    except (ValueError, KeyError, TypeError, RecursionError) as exc:
        return dict(result, reason=str(exc))


class Probe:
    """Only for a trusted, explicitly selected local program or built-in probe. Never execute text from a model."""
    def __init__(self, script, action, data, timeout=20):
        self.script = resolve_probe_script(script).resolve()
        self.action = action
        self.data, self.timeout = Path(data).resolve(), timeout
        self.source = "check:" + hashlib.sha256(self.script.read_bytes()).hexdigest()

    @classmethod
    def from_builtin(cls, name: str, action: str, data: str | Path, *, timeout: float = 60):
        return cls(f"@{name}", action, data, timeout=timeout)

    def __call__(self, task):
        model = decode(self.data.read_bytes())
        expected = dict(goal=task["target"], context=task["context"]["id"], action=self.action,
                        input_sha256=digest(model), script_sha256=self.source.split(":")[1])
        require(isinstance(model, dict) and all(model[k] == expected[k] for k in ("goal", "context")),
                "input belongs to a different problem")
        env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT")
               if k in os.environ}
        with tempfile.TemporaryDirectory() as d:
            env.update(HOME=d, USERPROFILE=d, TMPDIR=d, TEMP=d, TMP=d,
                       PYTHONUTF8="1", PYTHONNOUSERSITE="1", ARIS_TEST_OFFLINE="1")
            try:
                p = subprocess.run([sys.executable, "-B", self.script, self.action, self.data],
                                   cwd=d, capture_output=True, timeout=self.timeout, env=env)
                result = classify(p.returncode, p.stdout, **expected)
            except (OSError, subprocess.TimeoutExpired) as exc:
                result = dict(classification="execution_failure", reason=type(exc).__name__,
                              tool_status="failure", proof_verdict=None)
        kind = {"execution_failure": "tool_failure", "check_completed": "observation"}.get(
            result["classification"], result["classification"])
        return {"target": task["target"], "source_ref": self.source, "type": kind,
                "detail": result.get("status", result.get("reason")), "artifact": result}

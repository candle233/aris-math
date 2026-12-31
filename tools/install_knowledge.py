"""Plan or apply the optional project-local math-rag registration.

The native installers own skill links and persist our fingerprint in their
existing manifest. No global MCP config, secondary registry or database writes.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import sys

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins/aris-knowledge"
SERVER = ROOT / "mcp-servers/math-rag/server.py"
NAME = "math-rag"
BEGIN, END = "# BEGIN ARIS math-rag", "# END ARIS math-rag"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "duplicate key in .mcp.json")
    return result


def as_toml(text):
    try:
        import tomllib
    except ImportError:
        try:
            import tomli as tomllib
        except ImportError:
            raise ValueError("Codex MCP configuration needs Python 3.11+ or tomli") from None
    return tomllib.loads(text)


def block(entry):
    return (f"\n{BEGIN}\n[mcp_servers.{NAME}]\n"
            f"command = {json.dumps(entry['command'], ensure_ascii=False)}\n"
            f"args = {json.dumps(entry['args'], ensure_ascii=False)}\n"
            f"env = {{ MATH_RAG_DB = {json.dumps(entry['env']['MATH_RAG_DB'], ensure_ascii=False)} }}\n"
            f"{END}\n")


def stamp(origin, entry):
    canonical = json.dumps(entry, sort_keys=True, separators=(",", ":")).encode()
    return origin + ":" + hashlib.sha256(canonical).hexdigest()


def configure(project, platform, enable, owner, path, raw):
    """Remove only the unchanged entry previously installed by this host."""
    codex = platform == "codex"
    text = raw.decode("utf-8-sig") if raw is not None else ""
    key = "mcp_servers" if codex else "mcpServers"
    settings = (as_toml(text) if codex else json.loads(text, object_pairs_hook=unique)
                if raw is not None else {})
    require(isinstance(settings, dict) and isinstance(settings.get(key, {}), dict),
            f"invalid server table in {path}")
    servers = settings.get(key, {})
    desired = {"command": sys.executable, "args": ["-B", str(SERVER)],
               "env": {"MATH_RAG_DB": str(project / ".aris/knowledge/math_kb.sqlite")}}
    if not codex:
        desired["type"] = "stdio"
    origin = owner.partition(":")[0] if owner else (
        "new" if raw is None else "existing" if key in settings else "added-table")
    if NAME in servers:
        current = servers[NAME]
        owned = bool(owner and owner == stamp(origin, current))
        if owned and codex:
            owned = text.count(block(current)) == 1
        if not owned:
            if enable:
                require(current == desired and owner in ("", "external"),
                        f"existing or edited {NAME} in {path}; refusing to overwrite")
                return "external", raw
            print(f"Preserving user-managed {NAME} in {path}", file=sys.stderr)
            return "off", raw
        if enable and current == desired:
            return owner, raw
        if codex:
            text = text.replace(block(current), "", 1)
        del servers[NAME]
    elif not enable:
        return "off", raw
    if enable:
        servers[NAME] = desired
        settings[key] = servers
    elif not servers and origin != "existing":
        settings.pop(key, None)
    if codex:
        if enable:
            require(BEGIN not in text and END not in text, f"incomplete managed block in {path}")
            text += block(desired)
        require(as_toml(text) == settings, f"cannot safely merge {path}")
    else:
        text = json.dumps(settings, ensure_ascii=False, indent=2) + "\n"
    if not enable and origin == "new" and not settings and (not codex or not text):
        return "off", None
    return stamp(origin, desired) if enable else "off", text.encode("utf-8")


def update(path, raw, new):
    if raw == new:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    require((path.read_bytes() if path.exists() else None) == raw, f"{path} changed during install")
    if new is None:
        path.unlink()
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        tmp = Path(out.name)
        out.write(new)
    try:
        if path.exists():
            tmp.chmod(path.stat().st_mode)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def plan(project, platform, mode, apply=None):
    codex = platform == "codex"
    config = project / (".codex/config.toml" if codex else ".mcp.json")
    manifest = project / ".aris" / ("installed-skills-codex.txt" if codex else "installed-skills.txt")
    for target in (config, manifest):
        require(not target.is_symlink() and target.resolve() == target, f"refusing redirected path {target}")
    rows = manifest.read_text(encoding="utf-8-sig").splitlines() if manifest.exists() else []
    owner = next((r.split("\t")[1] for r in rows if r.startswith("knowledge_mcp\t")), "")
    enable = mode == "on"
    names = []
    if enable:
        require(SERVER.is_file() and SERVER.resolve().is_relative_to(ROOT), "missing math-rag server")
        directory = PLUGIN / "skills"
        for source in sorted(directory.glob("*/SKILL.md")):
            name = source.parent.name
            require(re.fullmatch(r"knowledge-[a-z0-9-]+", name) and source.resolve().is_relative_to(ROOT),
                    f"unexpected knowledge skill {name}")
            names.append(name)
        require(set(names) == {"knowledge-search", "knowledge-ingest", "knowledge-verify"},
                "incomplete aris-knowledge skill set")
    if not enable and not owner:
        return "off"
    original = config.read_bytes() if config.exists() else None
    marker, new = configure(project, platform, enable, owner, config, original)
    if apply is not None:
        require(marker == apply, "knowledge configuration changed during planning")
        update(config, original, new)
    return " ".join([marker, *names])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("platform", choices=("claude", "codex"))
    parser.add_argument("mode", choices=("on", "off"))
    parser.add_argument("--apply", metavar="PLAN")
    args = parser.parse_args()
    try:
        result = plan(args.project.resolve(), args.platform, args.mode, args.apply)
        if not args.apply:
            sys.stdout.buffer.write(result.encode("ascii"))
    except (OSError, RuntimeError, ValueError) as exc:
        parser.error(str(exc))

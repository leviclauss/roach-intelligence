"""Reusable seam between the UI and the pipeline scripts.

This module is the ONE place the web UI talks to the pipeline. It imports the
existing `scripts/transform.py` and `scripts/lint.py` and exposes small,
JSON-friendly functions over them. The compliance/quality rules are NOT
re-implemented here — they live in the scripts, once. Both the current Streamlit
app and a future FastAPI/React frontend consume this same module.

File layout is `DATA_DIR`-aware so the app can run locally against the repo's
own ./research + ./output, and in production against a mounted persistent volume
(e.g. /data on Fly.io). Rules/assets (templates, low-liquidity config) always
ship with the repo and are read from there.
"""
from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

# Make the stdlib-only pipeline scripts importable as modules.
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import lint as lint_mod  # noqa: E402  (after sys.path tweak)
import transform as transform_mod  # noqa: E402

# --- data locations ----------------------------------------------------------
# DATA_DIR holds the *mutable* pipeline data (research inputs, draft outputs).
# In prod this points at a persistent volume; locally it defaults to the repo.
DATA_DIR = Path(os.environ.get("DATA_DIR", str(REPO_ROOT)))
RESEARCH_DIR = DATA_DIR / "research"
OUTPUT_DIR = DATA_DIR / "output"

RESEARCH_SUFFIXES = (".md", ".txt", ".markdown")


class ConflictError(Exception):
    """Raised when a draft on disk changed since the editor last loaded it."""


def ensure_dirs() -> None:
    RESEARCH_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


# --- research docs -----------------------------------------------------------

@dataclass
class ResearchDoc:
    name: str
    path: Path
    size: int
    mtime: float


def list_research() -> list[ResearchDoc]:
    ensure_dirs()
    docs: list[ResearchDoc] = []
    for p in sorted(RESEARCH_DIR.iterdir()):
        if p.is_file() and p.suffix.lower() in RESEARCH_SUFFIXES:
            stat = p.stat()
            docs.append(ResearchDoc(p.name, p, stat.st_size, stat.st_mtime))
    return docs


def read_research(name: str) -> str:
    return (RESEARCH_DIR / _safe_name(name)).read_text(encoding="utf-8", errors="replace")


def save_research(name: str, content: str | bytes) -> Path:
    """Persist an uploaded/edited research doc. Returns the written path."""
    ensure_dirs()
    name = _safe_name(name)
    if Path(name).suffix.lower() not in RESEARCH_SUFFIXES:
        name = f"{name}.md"
    path = RESEARCH_DIR / name
    if isinstance(content, bytes):
        content = content.decode("utf-8", errors="replace")
    path.write_text(content, encoding="utf-8")
    return path


# --- candidate extraction (display hints, never fabrication) ------------------

def research_candidates(text: str) -> dict[str, list[str]]:
    """Editor hints pulled from the research: support candidates + risks."""
    return {
        "candidates": transform_mod.extract_candidates(text),
        "risks": transform_mod.find_risk_candidates(text),
    }


# --- transform: research -> draft --------------------------------------------

@dataclass
class TransformResult:
    ticker: str
    draft_name: str
    draft_path: Path
    text: str


def transform_research(research_name: str, ticker: str | None = None) -> TransformResult:
    """Render a draft from a research doc and write it to OUTPUT_DIR.

    Mirrors `transform.main` but uses the helper functions directly so we control
    the output path (the volume) and capture the rendered text for the editor.
    """
    ensure_dirs()
    source = RESEARCH_DIR / _safe_name(research_name)
    text = transform_mod.read_text(source)
    tk = transform_mod.guess_ticker(text, source, ticker)
    title = transform_mod.guess_title(text, source)
    candidates = transform_mod.extract_candidates(text)
    risks = transform_mod.find_risk_candidates(text)
    extra_tags = [
        t for t in dict.fromkeys(transform_mod.CASHTAG_RE.findall(text)) if t != tk
    ][:3]

    draft = transform_mod.render_draft(tk, title, candidates, risks, extra_tags)
    draft_name = f"{tk}_draft.md"
    draft_path = OUTPUT_DIR / draft_name
    draft_path.write_text(draft, encoding="utf-8")
    return TransformResult(tk, draft_name, draft_path, draft)


# --- drafts ------------------------------------------------------------------

# Pipeline stages, derived from a draft's actual content (this is what powers the
# sidebar status and previews the future Kanban board).
STATUS_NO_DRAFT = "no_draft"
STATUS_DRAFTING = "drafting"
STATUS_NEEDS_DISCLOSURE = "needs_disclosure"
STATUS_LINT_FAILING = "lint_failing"
STATUS_READY = "ready"

STATUS_LABEL = {
    STATUS_NO_DRAFT: "⚪ no draft",
    STATUS_DRAFTING: "📝 drafting",
    STATUS_NEEDS_DISCLOSURE: "🔒 needs disclosure",
    STATUS_LINT_FAILING: "❌ lint failing",
    STATUS_READY: "✅ ready",
}


@dataclass
class DraftInfo:
    name: str
    path: Path
    mtime: float
    status: str


def draft_name_for(research_name: str) -> str:
    """Best-effort guess of the draft filename a research doc would produce."""
    text = read_research(research_name)
    source = RESEARCH_DIR / _safe_name(research_name)
    return f"{transform_mod.guess_ticker(text, source, None)}_draft.md"


def list_drafts() -> list[DraftInfo]:
    ensure_dirs()
    out: list[DraftInfo] = []
    for p in sorted(OUTPUT_DIR.iterdir()):
        if p.is_file() and p.suffix.lower() == ".md":
            text = p.read_text(encoding="utf-8", errors="replace")
            status, _ = draft_status(text)
            out.append(DraftInfo(p.name, p, p.stat().st_mtime, status))
    return out


def read_draft(name: str) -> tuple[str, float]:
    """Return (text, mtime). mtime is the optimistic-lock token for saves."""
    path = OUTPUT_DIR / _safe_name(name)
    return path.read_text(encoding="utf-8", errors="replace"), path.stat().st_mtime


def save_draft(name: str, text: str, expected_mtime: float | None = None) -> float:
    """Write a draft. If expected_mtime is given and the file on disk is newer,
    raise ConflictError instead of clobbering a collaborator's edit."""
    ensure_dirs()
    path = OUTPUT_DIR / _safe_name(name)
    if expected_mtime is not None and path.exists():
        if path.stat().st_mtime > expected_mtime + 1e-6:
            raise ConflictError(
                f"{name} changed on disk since you opened it. Reload to see the "
                "latest version, or choose to overwrite."
            )
    path.write_text(text, encoding="utf-8")
    return path.stat().st_mtime


def draft_status(text: str):
    """Derive the pipeline stage from draft content + a live lint pass.

    Returns (status, LintResult). Most-specific gate first: an unconfirmed
    disclosure is called out before generic lint failures; leftover [TODO]
    scaffolding marks a draft as still 'drafting'; a clean, lint-passing draft
    with no scaffolding is 'ready'.
    """
    result = lint_text(text)
    # Check for leftover scaffolding in the comment-stripped body only: the
    # template's instructional HTML comments legitimately mention "[FILL]"/"[TODO]"
    # and must not pin a finished draft to 'drafting' forever. (The linter strips
    # comments the same way.)
    scan = lint_mod.scan_comments_stripped(text)
    has_scaffold = ("[TODO" in scan) or ("[FILL" in scan)
    disclosure_err = any(f.code.startswith("DISCLOSURE") for f in result.errors)
    if disclosure_err:
        status = STATUS_NEEDS_DISCLOSURE
    elif result.errors:
        status = STATUS_LINT_FAILING
    elif has_scaffold:
        status = STATUS_DRAFTING
    else:
        status = STATUS_READY
    return status, result


# --- lint --------------------------------------------------------------------

def lint_text(text: str, ticker: str | None = None):
    """Structured lint result (errors/warnings/escalation). Safe to call live."""
    return lint_mod.lint_text(text, ticker)


# --- disclosure --------------------------------------------------------------

VALID_POSITIONS = ("none.", "long ${ticker}", "short ${ticker}")
_POSITION_LINE_RE = re.compile(r"(?m)^[ \t]*Position:.*$")


def disclosure_options(ticker: str) -> list[str]:
    """The exact, valid disclosure values a human may choose from."""
    return ["none.", f"long ${ticker}", f"short ${ticker}"]


def set_disclosure(text: str, value: str) -> str:
    """Replace the real 'Position:' line with `Position: <value>`.

    Targets the LAST Position line, which in the template is the live one (the
    instructional HTML comment above it contains example Position lines we must
    not touch). Does not validate — the linter remains the single arbiter of
    whether a disclosure is acceptable.
    """
    new_line = f"Position: {value}"
    matches = list(_POSITION_LINE_RE.finditer(text))
    if not matches:
        return text
    m = matches[-1]
    return text[: m.start()] + new_line + text[m.end():]


def cleaned_for_posting(text: str) -> str:
    """Draft with instructional HTML comments stripped — what a human copies to X."""
    stripped = lint_mod.scan_comments_stripped(text)
    # collapse the blank lines left behind by removed comment blocks
    return re.sub(r"\n{3,}", "\n\n", stripped).strip() + "\n"


# --- helpers -----------------------------------------------------------------

def _safe_name(name: str) -> str:
    """Reject path traversal; we only ever address files by bare name."""
    base = Path(name).name
    if base != name or base in ("", ".", ".."):
        raise ValueError(f"unsafe file name: {name!r}")
    return base

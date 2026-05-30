#!/usr/bin/env python3
"""Compliance / quality linter for X post drafts.

Run it on any draft before posting (see CLAUDE.md):
    python scripts/lint.py output/AEHR_draft.md

Exit codes:
    0  pass (may include warnings)
    1  fail (one or more errors)
    2  usage / file error

HARD FAILURES (errors):
    - Missing/blank/placeholder position DISCLOSURE.
    - Missing "not financial advice" DISCLAIMER.

WARNINGS (informational on normal tickers):
    - Price targets, hype language, guarantees of returns, urgency-to-buy,
      accuracy-risking absolutes.

LOW-LIQUIDITY ESCALATION:
    - If the draft's ticker is listed in config/low_liquidity_tickers.txt, every
      warning above is escalated to a hard FAILURE. Stricter, never looser.

Stdlib only. Python 3.9+. No network.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LOW_LIQ_FILE = REPO_ROOT / "config" / "low_liquidity_tickers.txt"

SECTION_RE = re.compile(r"^\s{0,3}#{1,6}\s+([A-Z][A-Z /&-]+?)\s*$")
POSITION_RE = re.compile(r"^\s*Position:\s*(.*?)\s*$", re.I | re.M)
CASHTAG_RE = re.compile(r"\$([A-Z]{1,6})\b")

PLACEHOLDER_TOKENS = ("[fill]", "[confirm]", "todo", "fill", "xxx", "<", ">", "___", "tbd", "[ ]")

VALID_POSITION_RE = re.compile(
    r"^(?:none\.?|(?:long|short)\s+\$?[A-Z]{1,6}\.?)$", re.I
)

# --- warning categories ------------------------------------------------------

HYPE_RE = re.compile(
    r"\b(to the moon|moon(?:ing|shot)?|this rips|ripping|can'?t lose|no[- ]brainer|"
    r"easy money|free money|print(?:ing)? money|lambo|rocket|\bgo(?:ing)? parabolic|"
    r"10x|100x|multibagger|ape in|aping|yolo|send it|loading the boat)\b",
    re.I,
)
GUARANTEE_RE = re.compile(
    r"\b(guarantee[ds]?|guaranteed returns?|sure thing|can'?t miss|will (?:definitely |surely )?(?:go up|moon|double|triple|rip)|risk[- ]free|locked in gains?)\b",
    re.I,
)
URGENCY_RE = re.compile(
    r"\b(buy now|get in (?:now|before|early)|before it'?s too late|last chance|"
    r"don'?t miss|act now|hurry|today only|right now while|loading up|load up|get in before)\b",
    re.I,
)
ABSOLUTE_RE = re.compile(
    r"\b(always|never|everyone|nobody|no one|guaranteed|definitely|certainly|"
    r"without (?:a )?doubt|100%|obviously|undeniabl[ey])\b",
    re.I,
)
# Price targets: a "$" immediately followed by a number (price-like), but NOT a
# cashtag ($AEHR) and NOT a market-cap/revenue magnitude ($5B, $40 million, $3bn).
# We capture the full number AND its trailing unit word, then decide in code, so
# digit backtracking can't shrink the match and defeat the magnitude exclusion.
PRICE_TARGET_RE = re.compile(r"\$\s?\d[\d,]*(?:\.\d+)?\s?([A-Za-z%]*)")
MAGNITUDE_UNITS = {"b", "bn", "billion", "m", "mm", "mn", "million",
                   "k", "thousand", "t", "tn", "trillion", "%"}
PT_PHRASE_RE = re.compile(
    r"\b(price target|target price|\bPT\b|fair value|worth \$?\d|valu(?:e|ation) of \$?\d)\b",
    re.I,
)


class Finding:
    def __init__(self, level: str, code: str, msg: str, line: int | None = None):
        self.level = level  # "ERROR" or "WARN"
        self.code = code
        self.msg = msg
        self.line = line

    def render(self) -> str:
        loc = f"L{self.line}: " if self.line else ""
        return f"  [{self.level}] {self.code}: {loc}{self.msg}"

    def to_dict(self) -> dict:
        """JSON-serializable view (used by the web UI and the future API)."""
        return {"level": self.level, "code": self.code, "msg": self.msg, "line": self.line}


class LintResult:
    """Structured outcome of linting one draft.

    This is the programmatic seam the web UI (and a future JSON API) consume so
    they never have to re-implement or shell out to the CLI. The rules live here,
    once.
    """

    def __init__(self, ticker: str | None, escalate: bool, findings: list[Finding]):
        self.ticker = ticker
        self.escalate = escalate  # True when low-liquidity strict mode is on
        self.findings = findings

    @property
    def errors(self) -> list[Finding]:
        return [f for f in self.findings if f.level == "ERROR"]

    @property
    def warnings(self) -> list[Finding]:
        return [f for f in self.findings if f.level == "WARN"]

    @property
    def passed(self) -> bool:
        """A draft passes when it has zero errors (warnings are allowed)."""
        return not self.errors


def lint_text(
    text: str,
    explicit_ticker: str | None = None,
    low_liq: set[str] | None = None,
) -> LintResult:
    """Lint draft text and return structured findings.

    Pure given its inputs (no file I/O, no printing, no sys.exit), so it is safe
    to call live on every keystroke from the web UI. `main()` is a thin wrapper
    over this, which keeps CLI and UI behavior identical by construction.
    """
    sections = parse_sections(text)
    ticker = detect_ticker(text, sections, explicit_ticker)
    if low_liq is None:
        low_liq = load_low_liquidity()
    escalate = bool(ticker and ticker in low_liq)

    findings: list[Finding] = []
    check_disclosure(sections, findings)
    check_disclaimer(text, sections, findings)
    check_quality(text, findings, escalate)
    return LintResult(ticker, escalate, findings)


def load_low_liquidity() -> set[str]:
    if not LOW_LIQ_FILE.is_file():
        return set()
    out: set[str] = set()
    for line in LOW_LIQ_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            out.add(line.lstrip("$").upper())
    return out


def parse_sections(text: str) -> dict[str, str]:
    sections: dict[str, list[str]] = {}
    current = "_preamble"
    sections[current] = []
    for line in text.splitlines():
        m = SECTION_RE.match(line)
        if m:
            current = m.group(1).strip().upper()
            sections.setdefault(current, [])
        else:
            sections[current].append(line)
    return {k: "\n".join(v) for k, v in sections.items()}


def line_of(text: str, needle_match: re.Match) -> int:
    return text.count("\n", 0, needle_match.start()) + 1


def detect_ticker(text: str, sections: dict[str, str], explicit: str | None) -> str | None:
    if explicit:
        return explicit.lstrip("$").upper()
    # prefer the position disclosure if it names a ticker (ignore comment examples)
    pos = POSITION_RE.search(scan_comments_stripped(sections.get("DISCLOSURE", "")))
    if pos:
        m = re.search(r"\b(?:long|short)\s+\$?([A-Z]{1,6})\b", pos.group(0), re.I)
        if m:
            return m.group(1).upper()
    tags = CASHTAG_RE.findall(sections.get("CASHTAGS", "")) or CASHTAG_RE.findall(text)
    if tags:
        return tags[0].upper()
    return None


# --- checks ------------------------------------------------------------------

def check_disclosure(sections: dict[str, str], findings: list[Finding]) -> None:
    raw = sections.get("DISCLOSURE")
    if raw is None:
        findings.append(Finding("ERROR", "DISCLOSURE_MISSING",
                                "No '## DISCLOSURE' section found."))
        return
    # Ignore the instructional HTML comment (which contains example Position lines).
    body = scan_comments_stripped(raw)
    m = POSITION_RE.search(body)
    if not m:
        findings.append(Finding("ERROR", "DISCLOSURE_NO_POSITION",
                                "DISCLOSURE has no 'Position:' line."))
        return
    value = m.group(1).strip()
    low = value.lower()
    if not value:
        findings.append(Finding("ERROR", "DISCLOSURE_BLANK",
                                "Position disclosure is blank. Set 'Position: none.' "
                                "or 'Position: long/short $TICKER'."))
        return
    if any(tok in low for tok in PLACEHOLDER_TOKENS):
        findings.append(Finding("ERROR", "DISCLOSURE_PLACEHOLDER",
                                f"Position disclosure still a placeholder: {value!r}. "
                                "A human must explicitly confirm it."))
        return
    if not VALID_POSITION_RE.match(value):
        findings.append(Finding("ERROR", "DISCLOSURE_INVALID",
                                f"Position disclosure {value!r} is not valid. Use exactly "
                                "'none.', 'long $TICKER', or 'short $TICKER'."))


def check_disclaimer(text: str, sections: dict[str, str], findings: list[Finding]) -> None:
    haystack = sections.get("DISCLAIMER", "") or text
    if not re.search(r"not financial advice", haystack, re.I):
        findings.append(Finding("ERROR", "DISCLAIMER_MISSING",
                                "Missing required 'not financial advice' disclaimer."))


def scan_comments_stripped(text: str) -> str:
    """Remove HTML comments so candidate hints/instructions don't trip warnings."""
    return re.sub(r"<!--.*?-->", "", text, flags=re.S)


def check_quality(text: str, findings: list[Finding], escalate: bool) -> None:
    level = "ERROR" if escalate else "WARN"
    scan = scan_comments_stripped(text)

    def flag(rx: re.Pattern, code: str, label: str) -> None:
        for m in rx.finditer(scan):
            findings.append(Finding(level, code, f"{label}: {m.group(0)!r}",
                                    line_of(scan, m)))

    # Price targets: skip dollar amounts whose trailing unit is a magnitude
    # ($5B, $40 million, 30%) — those are sizing, not price targets.
    for m in PRICE_TARGET_RE.finditer(scan):
        unit = m.group(1).lower().rstrip(".")
        if unit in MAGNITUDE_UNITS:
            continue
        text_match = m.group(0).rstrip()
        # strip a trailing non-magnitude word we accidentally captured (e.g. "$120 stock")
        if m.group(1) and unit not in MAGNITUDE_UNITS:
            text_match = text_match[: m.start(1) - m.start(0)].rstrip()
        findings.append(Finding(level, "PRICE_TARGET",
                                f"possible price target: {text_match!r}", line_of(scan, m)))
    flag(PT_PHRASE_RE, "PRICE_TARGET", "price-target phrasing")
    flag(HYPE_RE, "HYPE", "hype language")
    flag(GUARANTEE_RE, "GUARANTEE", "guarantee of returns")
    flag(URGENCY_RE, "URGENCY", "urgency to buy")
    flag(ABSOLUTE_RE, "ABSOLUTE", "accuracy-risking absolute")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Lint an X post draft for compliance/quality.")
    parser.add_argument("draft", help="path to the draft markdown file")
    parser.add_argument("--ticker", help="override ticker (otherwise inferred)")
    args = parser.parse_args(argv)

    path = Path(args.draft)
    if not path.is_file():
        print(f"error: draft not found: {path}", file=sys.stderr)
        return 2

    text = path.read_text(encoding="utf-8", errors="replace")

    result = lint_text(text, args.ticker)
    findings = result.findings
    errors = result.errors
    warns = result.warnings

    print(f"Linting: {path}")
    print(f"Ticker: {result.ticker or 'unknown'}"
          + (f"  [LOW-LIQUIDITY — strict mode: warnings are failures]" if result.escalate else ""))

    if findings:
        for f in findings:
            print(f.render())
    else:
        print("  (no findings)")

    print(f"\nReminder: the viral version and the honest version must be the same sentence.")
    print(f"Result: {len(errors)} error(s), {len(warns)} warning(s).")

    if errors:
        print("FAIL — do not post until errors are resolved.")
        return 1
    if warns:
        print("PASS WITH WARNINGS — review each warning before posting.")
        return 0
    print("PASS.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

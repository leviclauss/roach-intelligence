# Researcher → Editor Protocol

How the researcher hands a deep-dive analysis to the editor pipeline. Read
alongside [CLAUDE.md](CLAUDE.md), which holds the non-negotiable rules. If
anything here conflicts with CLAUDE.md, CLAUDE.md wins.

## TL;DR

- The researcher drafts in **Gemini Deep Research / Google Docs** (the workshop).
- For hand-off, the researcher **exports to Markdown and commits one file per
  stock to `/research/`** (the contract).
- The committed `.md` — not the Doc — is what the editor consumes. The Doc can
  change after the fact; the committed file is the immutable, auditable record
  of exactly what the editor saw.

## Why committed `.md`, not Google Docs

| Factor | Committed `.md` in `/research/` | Google Docs as the source |
|---|---|---|
| **Network** | None needed. `transform.py` is "No network. Stdlib only." | Needs the Docs API + auth, breaking that guarantee |
| **Secrets** | Zero credentials. | Adds OAuth tokens — against CLAUDE.md's "no secrets / no external endpoints" rule |
| **Provenance** | git ties each `output/<TICK>_draft.md` to the exact source + commit | A Doc can be silently edited after the draft is made |
| **Honesty checks** | The "never invent claims" rule is verifiable — diff the draft against the committed source | Source is a moving target |
| **Already wired** | `transform.py research/<file> --ticker TICK` expects exactly this | Would need a fetch layer (out of MVP scope) |

A live Google Docs / Drive integration would mean network access and stored
credentials in a repo whose whole point is a careful, auditable, offline
editorial pipeline. That is out of scope for the MVP. Keep Docs as the place the
researcher writes; commit the export here.

## The research doc contract

`scripts/transform.py` extracts candidate text with simple heuristics (it never
fabricates). Hit these markers so extraction works cleanly:

1. **Filename = ticker.** `research/AEHR.md`. Used as a fallback ticker signal.
2. **First line is an `#` H1 title.** Becomes the draft title.
3. **A `Ticker: AEHR` (or `Symbol: AEHR`) line near the top.** The most reliable
   ticker signal — beats filename and cashtag guessing.
4. **Write support as bullet points** (`-`, `*`, or `1.`). These are pulled in as
   candidate lines. Only bullets **30–240 characters** long are picked up, so
   keep each point a tight, self-contained sentence.
5. **Put risks under a heading whose text contains one of:**
   `risk` / `bear` / `concern` / `headwind` / `downside` / `threat`. The bullets
   under it feed the draft's "WHAT WOULD CHANGE MY MIND" line.

A suggested section layout (see `templates/research_doc_template.md`):

```
# <Company> — <short title>

Ticker: TICK

## Thesis
...one or two sentences...

## Why it's non-obvious
- ...
- ...

## Supporting points
- ...
- ...

## Risks / what would change the thesis
- ...
- ...
```

`research/AEHR_example.md` is a complete, working reference that follows this
shape.

## What the researcher must NOT put in the doc

These are deliberately *not* part of the research contract, to keep the
pipeline's guardrails intact:

- **No position / disclosure.** Disclosure is a human `[FILL]` step at the draft
  stage (CLAUDE.md rule #1). The transform never auto-fills it; the linter fails
  until a human types the true position.
- **No price targets** (e.g. "fair value $40", "$120 PT"). The linter flags
  these, and for low-liquidity tickers it fails on them.
- **No hype, urgency, guarantees, or absolutes.** Same reason — the editor's job
  is to stay honest, and the linter enforces it.

Keep the research factual and grounded. The editor turns it into an honest post;
the doc should give the editor true claims to work from, not framing.

## End-to-end flow

1. Researcher finishes a deep dive in Gemini Deep Research / Google Docs.
2. Export to Markdown; save as `research/<TICKER>.md` following the contract above.
3. Commit it. (The commit is the hand-off.)
4. Editor runs `python scripts/transform.py research/<TICKER>.md --ticker TICK`.
5. Editor fills the `[TODO]`s and the `[FILL]` disclosure in `output/<TICK>_draft.md`.
6. Editor runs `python scripts/lint.py output/<TICK>_draft.md` — must pass.
7. A human reviews, edits, and posts **manually**.

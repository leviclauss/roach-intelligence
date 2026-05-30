# roach-intelligence

An MVP editorial + distribution pipeline. A semiconductor/packaging engineer
writes deep-dive stock analyses (via Gemini Deep Research); the editor turns each
into a well-crafted, honest X (Twitter) post + short thread. This repo produces
**draft text for a human to review and post manually** — it does not post
anything.

## How the work flows

1. **Researcher** writes a deep dive, exports it to Markdown, and commits one file
   per stock to `/research/`. See **[RESEARCH_PROTOCOL.md](RESEARCH_PROTOCOL.md)**
   for the hand-off contract and **[templates/research_doc_template.md](templates/research_doc_template.md)**
   to start from.
2. **Transform:** `python scripts/transform.py research/<file> --ticker TICK`
   emits a draft into `/output/` following `templates/x_post_template.md`. The
   disclosure field is written as a required `[FILL]` placeholder.
3. **Lint:** `python scripts/lint.py output/<draft>.md` — must pass before posting.
4. A human reviews, edits, and posts **manually**.

## Key docs

- **[CLAUDE.md](CLAUDE.md)** — project context and the non-negotiable rules
  (disclosure required, no price targets/hype, stricter rules for low-liquidity
  tickers, no auto-posting or trade-timing).
- **[RESEARCH_PROTOCOL.md](RESEARCH_PROTOCOL.md)** — how the researcher hands data
  to the editor: commit `.md` to `/research/` (not Google Docs), and the format
  the transform expects.

## Repo layout

```
/research/    deep-dive exports (markdown/txt), one file per stock
/templates/   the X post template + the research doc template
/scripts/     transform + linter (Python, stdlib only)
/output/      generated post drafts for human review
/config/      linter config (e.g. low-liquidity ticker list)
```

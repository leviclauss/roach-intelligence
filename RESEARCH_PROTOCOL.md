# Researcher → Editor Protocol

How the researcher hands a deep-dive analysis to the editor pipeline. Read
alongside [CLAUDE.md](CLAUDE.md), which holds the non-negotiable rules. If
anything here conflicts with CLAUDE.md, CLAUDE.md wins.

## TL;DR

- The researcher drafts in **Gemini Deep Research / Google Docs** (the workshop).
- For hand-off, the researcher gets the analysis into the pipeline's `research/`
  dir as one Markdown file per stock — either by **committing it to git** (the
  CLI flow) or by **uploading it through the web UI** (`webui/`). Both land in
  the same `research/` dir and feed the same scripts.
- **git is the system of record.** The committed `.md` — not the Doc, and not a
  copy that lives only on the server — is the immutable, auditable trace of
  exactly what the editor consumed. See [Two ways in](#two-ways-in-git-vs-the-web-ui)
  for the one place that matters: web-UI uploads don't reach git on their own.

## Why a `.md` file in `research/`, not a live Google Doc

The hand-off is a **Markdown file in `research/`**, not a link to a living Google
Doc the editor reads through an integration. Whether that file arrives via git or
the web-UI upload, the file-based approach wins for the same reasons:

| Factor | A `.md` file in `research/` | Google Docs as the live source |
|---|---|---|
| **Network** | The scripts are "No network. Stdlib only." | Needs the Docs API + auth, breaking that guarantee |
| **Secrets** | No credentials to read the source. | Adds OAuth tokens — against CLAUDE.md's "no secrets / no external endpoints" rule |
| **Provenance** | A frozen snapshot of exactly what the editor saw (immutable once committed — see [Two ways in](#two-ways-in-git-vs-the-web-ui)) | A Doc can be silently edited after the draft is made |
| **Honesty checks** | The "never invent claims" rule is verifiable — diff the draft against the source file | Source is a moving target |
| **Already wired** | `transform.py research/<file> --ticker TICK` and `webui/core.py` both expect a file here | Would need a fetch layer (out of MVP scope) |

A live Google Docs / Drive integration would mean network access and stored
credentials in a repo whose whole point is a careful, auditable editorial
pipeline. That is out of scope for the MVP. Keep Docs as the place the researcher
*writes*; the thing that enters the pipeline is a file.

## Two ways in: git vs the web UI

There are two sanctioned ways to get a research doc into `research/`. They feed
the **same** scripts (`transform.py` / `lint.py` via `webui/core.py`), so the
[doc contract](#the-research-doc-contract) below applies identically to both.
They differ in one thing that matters for this project: whether the file lands in
git.

| Path | How | Where the file lives | In git? |
|---|---|---|---|
| **CLI / git** | Save the export as `research/<TICKER>.md` and commit it | Repo working tree | **Yes** |
| **Web UI** | *Upload research doc* in the app (`core.py:save_research`) | `DATA_DIR/research` — the repo locally, but a **persistent volume** (`/data`) in a deployed/Fly.io instance | **Local: yes. Deployed: no** — the volume is not version-controlled |

**The gap, stated plainly:** a doc uploaded through the *deployed* web UI lives
only on the server's volume until someone commits it. It survives restarts, but
it is not version-controlled, has no history (saves are last-write-wins), and is
a single point of failure. That is the same weakness — mutable, no audit trail —
that made us reject a live Google Doc as the source. We should not let the
deployed UI quietly become that.

**So, the rule of thumb:** **git is the system of record for what a post was
published from.** The CLI flow gets this for free. For the deployed UI, the
volume is the live workspace, but **anything that produced a posted draft should
be committed back to the repo** so the published claim keeps a verifiable source.
This is a discipline today, not something the tooling enforces — see
[v2](#v2-later-close-the-provenance-gap-in-tooling) for the real fix.

## The research doc contract

`scripts/transform.py` extracts candidate text with simple heuristics (it never
fabricates). The web UI calls the very same functions through `webui/core.py`, so
these markers matter no matter how the doc gets in. Hit them so extraction works
cleanly:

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
2. Export to Markdown following the [doc contract](#the-research-doc-contract).
3. Get it into `research/` as `<TICKER>.md`, either way:
   - **CLI / git:** save the file and commit it. (The commit is the hand-off.)
   - **Web UI:** *Upload research doc* in the app. If you're on the deployed
     instance, commit the file back to the repo too (see
     [Two ways in](#two-ways-in-git-vs-the-web-ui)).
4. Transform it into a draft:
   - **CLI:** `python scripts/transform.py research/<TICKER>.md --ticker TICK`
   - **Web UI:** *Transform* the doc — same output, written to `output/`.
5. Editor fills the `[TODO]`s and the `[FILL]` disclosure (the UI exposes a
   disclosure picker; it is still never auto-filled).
6. Lint it — `python scripts/lint.py output/<TICK>_draft.md` (the UI lints live).
   Must pass.
7. A human reviews, edits, and posts **manually**. No tool posts to X.

## v2 (later): close the provenance gap in tooling

The "commit your deployed-UI uploads back to git" step above is a discipline, and
disciplines rot. This repo's whole posture is that rules are *enforced*, not
hoped for, so the real fix is tooling, not a stern paragraph:

- Have the seam (`webui/core.py`) commit-and-push `DATA_DIR`'s `research/` +
  `output/` back to the repo on save — or expose a "snapshot to git" / export
  action — so every uploaded doc and draft gets a version-controlled trace
  automatically.
- This belongs behind `core.py`, the single integration point both the current
  app and a future FastAPI/React frontend share, so it lands once.

Until that exists, treat git as the system of record by hand.

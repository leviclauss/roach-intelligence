"""roach-intelligence — pipeline web UI (v1, Streamlit).

A small deployed tool for two collaborators to manage research docs and turn them
into compliant X post drafts. It is a thin UI over `webui/core.py`, which is the
only thing that talks to the pipeline scripts. The compliance rules (disclosure,
disclaimer, hype/urgency/price-target/absolute checks, low-liquidity escalation)
all live in scripts/lint.py and are surfaced here, never re-implemented.

Hard product rules honored here (see CLAUDE.md):
- The DISCLOSURE is never auto-filled. The human picks one of three exact values.
- There is NO post button and NO scheduling. Posting to X is manual, always.

Auth: Google OIDC via Streamlit's native login. Access is restricted to an email
allowlist (ALLOWED_EMAILS). Set AUTH_DISABLED=1 for local development only.
"""
from __future__ import annotations

import os
import sys

import streamlit as st

# Ensure sibling `core` imports regardless of how the app is launched
# (`streamlit run`, AppTest, or a future ASGI runner with a different cwd).
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import core  # noqa: E402

st.set_page_config(page_title="roach-intelligence", page_icon="🪳", layout="wide")


# --- auth --------------------------------------------------------------------

def _allowlist() -> set[str]:
    raw = os.environ.get("ALLOWED_EMAILS", "")
    return {e.strip().lower() for e in raw.split(",") if e.strip()}


def require_auth() -> str:
    """Gate the app behind Google sign-in + an email allowlist.

    Returns the authenticated user's email. Calls st.stop() for anyone who is
    not signed in or not on the allowlist, so nothing below ever renders for
    them.
    """
    if os.environ.get("AUTH_DISABLED", "").lower() in ("1", "true", "yes"):
        return os.environ.get("DEV_USER_EMAIL", "dev@localhost")

    try:
        logged_in = bool(st.user.is_logged_in)
    except Exception:
        logged_in = False

    if not logged_in:
        st.title("🪳 roach-intelligence")
        st.write("Editorial + distribution pipeline. Sign in to continue.")
        st.button("Sign in with Google", type="primary", on_click=st.login)
        st.caption("Access is limited to authorized editors.")
        st.stop()

    email = (st.user.email or "").lower()
    allow = _allowlist()
    if allow and email not in allow:
        st.title("🪳 roach-intelligence")
        st.error(f"`{email}` is not authorized for this tool.")
        st.button("Sign out", on_click=st.logout)
        st.stop()

    return email


# --- session helpers ---------------------------------------------------------
# The draft text lives in the NON-widget key `draft_content`. The text_area's own
# key carries a version suffix (`draft_ver`); to update the editor programmatically
# (e.g. applying a disclosure) we change `draft_content` and bump the version,
# which re-seeds a fresh widget. This avoids Streamlit's "can't modify a widget's
# state after it's instantiated" error.

def load_draft_into_editor(draft_name: str) -> None:
    text, mtime = core.read_draft(draft_name)
    st.session_state["draft_content"] = text
    st.session_state["draft_ver"] = st.session_state.get("draft_ver", 0) + 1
    st.session_state["open_draft"] = draft_name
    st.session_state["open_mtime"] = mtime
    st.session_state.pop("conflict", None)


# --- sidebar: pipeline -------------------------------------------------------

def render_sidebar(user_email: str) -> None:
    st.sidebar.title("🪳 roach-intelligence")
    st.sidebar.caption(f"Signed in as {user_email}")
    if os.environ.get("AUTH_DISABLED", "").lower() not in ("1", "true", "yes"):
        st.sidebar.button("Sign out", on_click=st.logout, use_container_width=True)

    st.sidebar.divider()
    st.sidebar.subheader("Add research")
    upload = st.sidebar.file_uploader(
        "Upload a research doc (.md / .txt)", type=["md", "txt", "markdown"]
    )
    if upload is not None:
        path = core.save_research(upload.name, upload.getvalue())
        st.sidebar.success(f"Saved {path.name}")

    st.sidebar.divider()
    st.sidebar.subheader("Pipeline")

    drafts_by_name = {d.name: d for d in core.list_drafts()}
    docs = core.list_research()
    if not docs:
        st.sidebar.info("No research yet. Upload one above.")
    for doc in docs:
        draft_name = core.draft_name_for(doc.name)
        info = drafts_by_name.get(draft_name)
        status = info.status if info else core.STATUS_NO_DRAFT
        label = f"{core.STATUS_LABEL[status]} · {doc.name}"
        if st.sidebar.button(label, key=f"pick::{doc.name}", use_container_width=True):
            st.session_state["selected_research"] = doc.name
            # If a draft already exists, open it; otherwise clear the editor.
            if info:
                load_draft_into_editor(draft_name)
            else:
                st.session_state.pop("open_draft", None)
            st.rerun()


# --- main: research + draft --------------------------------------------------

def render_research_panel(research_name: str) -> None:
    st.subheader(f"Research · {research_name}")
    text = core.read_research(research_name)
    with st.expander("Research document", expanded=False):
        st.markdown(text)

    hints = core.research_candidates(text)
    col_a, col_b = st.columns(2)
    with col_a:
        st.markdown("**Candidate support lines**")
        if hints["candidates"]:
            for c in hints["candidates"]:
                st.markdown(f"- {c}")
        else:
            st.caption("No candidates extracted.")
    with col_b:
        st.markdown("**Candidate risks**")
        if hints["risks"]:
            for r in hints["risks"]:
                st.markdown(f"- {r}")
        else:
            st.caption("No risk lines found.")

    draft_name = core.draft_name_for(research_name)
    exists = (core.OUTPUT_DIR / draft_name).exists()
    label = "Re-transform (overwrites draft)" if exists else "Transform → draft"
    if exists:
        st.warning(f"A draft already exists: `{draft_name}`. Re-transforming overwrites it.")
    if st.button(label, type="primary"):
        result = core.transform_research(research_name)
        load_draft_into_editor(result.draft_name)
        st.rerun()


def render_findings(result) -> None:
    if result.escalate:
        st.error(
            f"🔒 LOW-LIQUIDITY — strict mode for **{result.ticker}**: "
            "every warning below is a hard failure."
        )
    if not result.findings:
        st.success("No findings. Clean draft.")
        return
    for f in result.findings:
        loc = f"L{f.line} · " if f.line else ""
        line = f"**{f.code}** — {loc}{f.msg}"
        if f.level == "ERROR":
            st.markdown(f"🔴 {line}")
        else:
            st.markdown(f"🟡 {line}")


def render_draft_panel(draft_name: str) -> None:
    if st.session_state.get("open_draft") != draft_name:
        load_draft_into_editor(draft_name)

    st.subheader(f"Draft · {draft_name}")
    wkey = f"editor::{draft_name}::{st.session_state['draft_ver']}"

    edit_col, side_col = st.columns([3, 2])

    with edit_col:
        text = st.text_area(
            "Draft markdown",
            value=st.session_state["draft_content"],
            key=wkey,
            height=560,
        )
        # Keep the canonical (non-widget) copy in sync with live edits.
        st.session_state["draft_content"] = text
        current = text

        save_col, reload_col, force_col = st.columns(3)
        with save_col:
            if st.button("💾 Save", use_container_width=True):
                try:
                    new_mtime = core.save_draft(
                        draft_name, current, st.session_state.get("open_mtime")
                    )
                    st.session_state["open_mtime"] = new_mtime
                    st.success("Saved.")
                except core.ConflictError as e:
                    st.session_state["conflict"] = str(e)
        with reload_col:
            if st.button("↺ Reload from disk", use_container_width=True):
                load_draft_into_editor(draft_name)
                st.rerun()
        with force_col:
            if st.session_state.get("conflict"):
                if st.button("⚠️ Overwrite", use_container_width=True):
                    new_mtime = core.save_draft(draft_name, current, None)
                    st.session_state["open_mtime"] = new_mtime
                    st.session_state.pop("conflict", None)
                    st.success("Overwrote.")
        if st.session_state.get("conflict"):
            st.warning(st.session_state["conflict"])

    with side_col:
        # Live lint on the *current editor contents* (re-runs every change).
        current = st.session_state["draft_content"]
        result = core.lint_text(current)
        status, _ = core.draft_status(current)

        st.markdown(f"**Status:** {core.STATUS_LABEL[status]}")
        st.markdown("### Linter")
        render_findings(result)

        st.markdown("### Disclosure")
        st.caption(
            "Required. Pick the TRUE position — it is never auto-filled. "
            "The linter fails until this is set."
        )
        ticker = result.ticker or "TICKER"
        options = core.disclosure_options(ticker)
        choice = st.radio(
            "Position",
            options,
            index=None,
            key=f"disc::{draft_name}",
            label_visibility="collapsed",
        )
        if st.button("Apply disclosure to draft", disabled=choice is None):
            st.session_state["draft_content"] = core.set_disclosure(current, choice)
            st.session_state["draft_ver"] += 1  # re-seed the editor widget
            st.rerun()

        if status == core.STATUS_READY:
            st.markdown("### Ready for manual posting")
            st.success("Lint is green and no scaffolding remains.")
            st.code(core.cleaned_for_posting(current), language="markdown")
            st.caption("Copy the text above and post to X manually. "
                       "This tool never posts or schedules.")


# --- app ---------------------------------------------------------------------

def main() -> None:
    user_email = require_auth()
    core.ensure_dirs()
    render_sidebar(user_email)

    open_draft = st.session_state.get("open_draft")
    selected = st.session_state.get("selected_research")

    if not selected and not open_draft:
        st.title("🪳 roach-intelligence")
        st.write(
            "Pick a research doc from the sidebar to view candidates and "
            "transform it into a draft, or open an existing draft to edit and lint it."
        )
        st.info(
            "Workflow: **upload research → transform → fill the draft → set the "
            "disclosure → lint green → copy & post to X manually.**"
        )
        return

    if selected:
        render_research_panel(selected)
        st.divider()
    if open_draft:
        render_draft_panel(open_draft)


if __name__ == "__main__":
    main()

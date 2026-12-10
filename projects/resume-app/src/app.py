# src/app.py
"""
app.py — Streamlit UI for the Resume App.
Five tabs: Configure, Run & Schedule, Results, Tracking, Logs.
Talks to FastAPI backend via api_client only.
"""

from pathlib import Path
import streamlit as st
import api_client

# ── Session state defaults ────────────────────────────────────────────────────
if "just_tracked_urls" not in st.session_state:
    st.session_state["just_tracked_urls"] = set()
if "pending_rationale" not in st.session_state:
    st.session_state["pending_rationale"] = None

st.set_page_config(
    page_title="Resume App",
    page_icon="📋",
    layout="wide",
)

# ── Global CSS: blinking connection badge ─────────────────────────────────────
st.markdown("""
<style>
@keyframes blink-conn {
  0%, 100% { opacity: 1; }
  50%       { opacity: 0.2; }
}
.conn-badge {
  display: inline-block;
  background: #1a6b3a;
  color: #6effa0;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.08em;
  padding: 2px 8px;
  border-radius: 4px;
  animation: blink-conn 1.4s ease-in-out infinite;
  margin-left: 4px;
  vertical-align: middle;
}
</style>
""", unsafe_allow_html=True)

st.title("📋 Resume App")


TRACKS = {
    "generic-saas": "Generic SaaS VP/Director",
    "data-ai": "Data + AI",
    "identity-security": "Identity + Security",
}

# ── OSS Data Framework detector ───────────────────────────────────────────────
# Checks job title + description for Iceberg and open-source big-data frameworks.
# Returns a list of detected labels (empty = no signal).
import re as _re

_OSS_DATA_PATTERNS = [
    ("🧊 Iceberg",     r"\biceberg\b"),
    ("🏔 Hudi",        r"\bhudi\b"),
    ("△ Delta Lake",   r"\bdelta[\s\-]lake\b"),
    ("⚡ Spark",       r"\bpyspark\b|\bspark[\s\-]sql\b|\bapache[\s\-]spark\b"),
    ("🌊 Flink",       r"\bapache[\s\-]flink\b|\bflink\b"),
    ("📨 Kafka",       r"\bapache[\s\-]kafka\b|\bkafka\b"),
    ("🔷 Trino",       r"\btrino\b|\bpresto\b"),
    ("🏗 dbt",         r"\bdbt\b"),
    ("🏠 Lakehouse",   r"\blakehouse\b|\bopen[\s\-]table[\s\-]format\b"),
    ("🦅 Kyuubi",      r"\bkyuubi\b"),
]


def _oss_signal(title: str, description: str = "") -> list:
    """Return list of OSS data framework labels found in title+description."""
    combined = (title + " " + description).lower()
    return [label for label, pat in _OSS_DATA_PATTERNS if _re.search(pat, combined)]


STATUS_LABELS = {
    "to_apply":     "📋 To Apply",
    "new":          "📋 To Apply",   # legacy alias
    "applied":      "✉️ Applied",
    "phone_screen": "📞 Phone Screen",
    "interview":    "🤝 Interview",
    "offer":        "🎉 Offer",
    "rejected":     "❌ Rejected",
    "passed":       "⏭ Passed",
}

tab_configure, tab_run, tab_results, tab_tracking, tab_companies, tab_logs = st.tabs([
    "⚙️ Configure", "▶ Run & Schedule", "📊 Results", "📌 Tracking", "🏢 Companies", "🪵 Logs"
])

# ── Tab 1: Configure ──────────────────────────────────────────────────────────
with tab_configure:
    st.header("Job Criteria Configuration")

    selected_track = st.radio(
        "Job Track",
        options=list(TRACKS.keys()),
        format_func=lambda k: TRACKS[k],
        horizontal=True,
    )

    try:
        track_config = api_client.get_track_config(selected_track)
    except Exception:
        st.error("Could not load config — is the API running on port 8000?")
        track_config = {"titles": [], "keywords": {"required": [], "preferred": [], "domain_exclude": []}}

    st.subheader("Job Titles")
    titles = st.text_area(
        "Titles (one per line)",
        value="\n".join(track_config.get("titles", [])),
        height=120,
    )

    st.subheader("Keywords")
    col1, col2 = st.columns(2)
    with col1:
        kw = track_config.get("keywords", {})
        required = st.text_area(
            "Required (one per line)",
            value="\n".join(kw.get("required", [])),
            height=150,
        )
        domain_exclude = st.text_area(
            "Domain Exclude (one per line)",
            value="\n".join(kw.get("domain_exclude", [])),
            height=150,
        )
    with col2:
        preferred = st.text_area(
            "Preferred (one per line)",
            value="\n".join(kw.get("preferred", [])),
            height=150,
        )

    st.subheader("Shared Filters")
    try:
        shared = api_client.get_shared_config()
    except Exception:
        shared = {"location": {"remote": True, "country": "US"},
                  "posting": {"max_days": 14}, "company": {"min_size": 50}}

    col3, col4, col5 = st.columns(3)
    with col3:
        remote = st.checkbox("Remote only", value=shared.get("location", {}).get("remote", True))
        country = st.text_input("Country", value=shared.get("location", {}).get("country", "US"))
    with col4:
        max_days = st.number_input(
            "Posted within (days)", min_value=1, max_value=90,
            value=shared.get("posting", {}).get("max_days", 14)
        )
    with col5:
        min_size = st.number_input(
            "Min company size", min_value=1,
            value=shared.get("company", {}).get("min_size", 50)
        )

    st.subheader("🚫 Role Filters")
    st.caption("Applied during LLM screening — filtered jobs appear in the Results tab with a reason.")
    filter_col1, filter_col2 = st.columns(2)
    with filter_col1:
        exclude_ic_roles = st.checkbox(
            "Exclude individual contributor roles",
            value=shared.get("filters", {}).get("exclude_ic_roles", True),
            help=(
                "Skips roles that are hands-on IC positions (e.g. Software Engineer, "
                "Data Scientist, ML Engineer) with no people management or leadership scope. "
                "Keeps VP, Director, Head of, Manager, and equivalent leadership titles."
            ),
        )
    with filter_col2:
        exclude_no_desc = st.checkbox(
            "Exclude jobs with no description",
            value=shared.get("filters", {}).get("exclude_no_desc", True),
            help="Jobs where the description could not be fetched are automatically skipped.",
            disabled=True,
        )
        st.caption("Always on — cannot score without a description.")

    st.subheader("LLM Settings")
    try:
        llm_cfg = api_client.get_llm_config()
    except Exception:
        llm_cfg = {"provider": "anthropic", "model": "claude-haiku-4-5-20251001", "max_tokens": 300}

    llm_col1, llm_col2, llm_col3 = st.columns(3)
    with llm_col1:
        provider_options = ["anthropic", "openrouter", "lmstudio"]
        current_provider = llm_cfg.get("provider", "anthropic")
        provider_idx = provider_options.index(current_provider) if current_provider in provider_options else 0
        llm_provider = st.selectbox("LLM Provider", options=provider_options, index=provider_idx)
    with llm_col2:
        llm_model = st.text_input("Model", value=llm_cfg.get("model", "claude-haiku-4-5-20251001"))
    with llm_col3:
        llm_max_tokens = st.number_input(
            "Max tokens", min_value=50, max_value=2000,
            value=int(llm_cfg.get("max_tokens", 300))
        )

    # ── LinkedIn Query Preview ─────────────────────────────────────────────────
    st.subheader("🔍 LinkedIn Search Query")
    st.caption("Auto-built from your titles and required keywords above. Edit to override.")

    def _build_preview(titles_text, required_text):
        titles = [t.strip() for t in titles_text.strip().splitlines() if t.strip()]
        aliases = track_config.get("title_aliases", [])
        all_titles = titles + aliases
        req = [k.strip() for k in required_text.strip().splitlines() if k.strip()]
        title_clause = " OR ".join(f'"{t}"' for t in all_titles)
        kw_clause = " OR ".join(f'"{k}"' for k in req[:4])
        if title_clause and kw_clause:
            return f"({title_clause}) AND ({kw_clause})"
        return f"({title_clause})" if title_clause else ""

    auto_query = _build_preview(titles, required)
    # Show existing manual override if set, otherwise show auto-built
    current_query = track_config.get("search_query") or auto_query
    search_query = st.text_area(
        "LinkedIn boolean query",
        value=current_query,
        height=100,
        label_visibility="collapsed",
    )
    if search_query != auto_query and search_query.strip():
        st.caption("⚠️ Using manual override — clear this field to revert to auto-generated.")
    else:
        st.caption(f"✅ Auto-generated from {len([t for t in titles.splitlines() if t.strip()])} titles + {len([k for k in required.splitlines() if k.strip()])} required keywords.")

    if st.button("💾 Save LLM Config"):
        updated_llm = {**llm_cfg, "provider": llm_provider, "model": llm_model,
                       "max_tokens": int(llm_max_tokens)}
        ok = api_client.save_llm_config(updated_llm)
        st.success("LLM config saved!") if ok else st.error("Save failed.")

    # ── Candidate Profile ──────────────────────────────────────────────────────
    st.subheader("👤 Candidate Profile")
    st.caption(
        "This profile is sent to the LLM when computing the **Profile Match** score. "
        "Keep it as a rich, dense summary of your background — 2-5 paragraphs is ideal."
    )
    try:
        profile_cfg = api_client.get_profile()
    except Exception:
        profile_cfg = {"scoring_summary": "", "name": ""}

    profile_name = st.text_input("Name", value=profile_cfg.get("name", ""))
    profile_summary = st.text_area(
        "Scoring summary (sent to LLM for profile-match scoring)",
        value=profile_cfg.get("scoring_summary", ""),
        height=300,
    )
    if st.button("💾 Save Profile"):
        updated_profile = {**profile_cfg, "name": profile_name, "scoring_summary": profile_summary}
        ok = api_client.save_profile(updated_profile)
        st.success("Profile saved!") if ok else st.error("Save failed.")

    if st.button("💾 Save Config", type="primary"):
        def parse_lines(text):
            return [line.strip() for line in text.strip().splitlines() if line.strip()]

        updated_track = {
            **track_config,
            "search_query": search_query.strip() if search_query.strip() != auto_query else "",
            "titles": parse_lines(titles),
            "keywords": {
                "required": parse_lines(required),
                "preferred": parse_lines(preferred),
                "domain_exclude": parse_lines(domain_exclude),
            },
        }
        ok1 = api_client.save_track_config(selected_track, updated_track)
        updated_shared = {
            "location": {"remote": remote, "country": country},
            "posting": {"max_days": int(max_days)},
            "company": {"min_size": int(min_size)},
            "keywords_file": "config/keywords.yaml",
            "filters": {
                "exclude_ic_roles": exclude_ic_roles,
                "exclude_no_desc": True,
            },
        }
        ok2 = api_client.save_shared_config(updated_shared)
        if ok1 and ok2:
            st.success("Config saved!")
        else:
            st.error("Save failed — check API connection.")


# ── Tab 2: Run & Schedule ─────────────────────────────────────────────────────
with tab_run:
    st.header("Run & Schedule")

    # ── Track selector (full width) ───────────────────────────────────────────
    run_track = st.selectbox(
        "Track to run",
        options=["all"] + list(TRACKS.keys()),
        format_func=lambda k: "All tracks" if k == "all" else TRACKS[k],
    )

    # ── Query preview (full width) ────────────────────────────────────────────
    from config import load_track as _load_track, build_linkedin_query as _build_q, load_shared_criteria as _load_shared
    try:
        _shared = _load_shared()
        _max_days = _shared.get("posting", {}).get("max_days", 1)
        _f_tpr = f"r{_max_days * 86400}"
        preview_tracks = list(TRACKS.keys()) if run_track == "all" else [run_track]

        st.markdown("#### 🔍 Queries that will be submitted to LinkedIn")
        for _t in preview_tracks:
            _tc = _load_track(_t)
            _q = _tc.get("search_query") or _build_q(_tc)
            _encoded = _q.replace(" ", "%20")
            _url = (
                f"https://www.linkedin.com/jobs/search/"
                f"?keywords={_encoded}"
                f"&location=United%20States"
                f"&f_WT=2&f_TPR={_f_tpr}&sortBy=DD"
            )
            with st.expander(f"**{TRACKS[_t]}**", expanded=True):
                st.code(_q, language=None)
                st.caption(
                    f"📅 Last {_max_days} day(s) &nbsp;·&nbsp; 🌐 Remote only &nbsp;·&nbsp; "
                    f"🇺🇸 United States &nbsp;·&nbsp; [Verify on LinkedIn ↗]({_url})"
                )
    except Exception as _e:
        st.warning(f"Could not load query preview: {_e}")

    # ── Run button + status ───────────────────────────────────────────────────
    col_run, col_status = st.columns([1, 2])
    with col_run:
        if st.button("▶ Run Now", type="primary"):
            with st.spinner("Running job search..."):
                try:
                    result = api_client.trigger_run(track=run_track, source="ui")
                    st.success(
                        f"Done! Found {result.get('jobs_found', 0)} jobs. "
                        f"Run ID: {result.get('run_id')}"
                    )
                except Exception as e:
                    st.error(f"Run failed: {e}")

    with col_status:
        st.subheader("Last Run Status")
        try:
            status = api_client.get_run_status()
            if status.get("status") == "no_runs":
                st.info("No runs yet.")
            else:
                st.metric("Jobs Found", status.get("jobs_found", 0))
                st.caption(f"Run ID: {status.get('run_id')}")
                st.caption(f"Track: {status.get('track')}")
                st.caption(f"Completed: {status.get('completed_at', 'unknown')}")
        except Exception:
            st.warning("Could not load run status.")

    st.divider()
    st.subheader("Daily Schedule")
    try:
        schedule = api_client.get_schedule()
    except Exception:
        schedule = {"enabled": False, "hour": 8, "minute": 0, "tracks": "all", "next_run": None}

    col_s1, col_s2, col_s3 = st.columns(3)
    with col_s1:
        enabled = st.checkbox("Enable daily schedule", value=schedule.get("enabled", False))
    with col_s2:
        hour = st.number_input("Hour (24h)", min_value=0, max_value=23, value=schedule.get("hour", 8))
    with col_s3:
        minute = st.number_input("Minute", min_value=0, max_value=59, value=schedule.get("minute", 0))

    if schedule.get("next_run"):
        st.caption(f"Next run: {schedule['next_run']}")

    if st.button("💾 Save Schedule"):
        ok = api_client.save_schedule({
            "enabled": enabled,
            "hour": int(hour),
            "minute": int(minute),
            "tracks": "all",
        })
        st.success("Schedule saved!") if ok else st.error("Save failed.")

    # ── ATS Direct Search ─────────────────────────────────────────────────────
    st.divider()
    st.subheader("🏢 ATS Direct Search")
    st.caption(
        "Scrapes company job portals directly via Greenhouse / Lever APIs — "
        "no LinkedIn, no Playwright. Runs all companies in parallel. "
        "Results appear in the **Tracking** tab alongside LinkedIn results."
    )

    try:
        _ats_companies = api_client.list_ats_companies()
        _ats_names = [c["company"] for c in _ats_companies]
        _ats_by_type = {}
        for c in _ats_companies:
            _ats_by_type.setdefault(c["ats_type"], []).append(c["company"])
    except Exception:
        _ats_names = []
        _ats_by_type = {}

    if _ats_names:
        # Show breakdown by ATS type
        _info_parts = [f"**{t.title()}** ({', '.join(names)})" for t, names in sorted(_ats_by_type.items())]
        st.info("  ·  ".join(_info_parts))

    ats_col1, ats_col2 = st.columns([2, 1])
    with ats_col1:
        ats_selected = st.multiselect(
            "Companies to scrape (all selected = scrape everything)",
            options=_ats_names,
            default=_ats_names,
            help="Deselect companies to run a partial scrape.",
        )
    with ats_col2:
        ats_track = st.selectbox(
            "Track for scoring",
            options=list(TRACKS.keys()),
            index=list(TRACKS.keys()).index("identity-security")
                if "identity-security" in TRACKS else 0,
            format_func=lambda k: TRACKS[k],
            key="ats_track_select",
        )

    ats_run_col, ats_status_col = st.columns([1, 2])
    with ats_run_col:
        if st.button("▶ Run ATS Search", type="primary", disabled=not ats_selected):
            with st.spinner(f"Scraping {len(ats_selected)} companies in parallel…"):
                try:
                    res = api_client.trigger_ats_run(
                        companies=ats_selected if ats_selected != _ats_names else None,
                        track=ats_track,
                    )
                    st.success(
                        f"Done!  **{res.get('jobs_found', 0)} jobs** kept, "
                        f"{res.get('jobs_skipped', 0)} filtered.  "
                        f"Run ID: `{res.get('run_id')}`"
                    )
                except Exception as e:
                    st.error(f"ATS run failed: {e}")

    with ats_status_col:
        if _ats_companies:
            _gh = len(_ats_by_type.get("greenhouse", []))
            _lv = len(_ats_by_type.get("lever", []))
            _wd = len(_ats_by_type.get("workday", []))
            st.metric("Registered companies", len(_ats_names))
            st.caption(
                f"Greenhouse: {_gh}  ·  Lever: {_lv}"
                + (f"  ·  Workday (stub): {_wd}" if _wd else "")
            )


# ── Tab 3: Results ────────────────────────────────────────────────────────────
with tab_results:
    st.header("Results")
    # Load target company names once for ★ badge
    try:
        _target_company_names = {
            c["name"].lower() for c in api_client.get_companies() if c.get("enabled")
        }
    except Exception:
        _target_company_names = set()

    # ── Rationale prompt (shown after track/discard if agent asks) ────────────
    pending = st.session_state.get("pending_rationale")
    if pending:
        action_verb = "track" if pending.get("action") == "tracked" else "skip"
        with st.info(
            f"🤖 **{pending.get('question', f'Why did you {action_verb} this?')}**\n\n"
            f"_{pending.get('title')} at {pending.get('company')}_"
        ):
            pass
        col_r1, col_r2, col_r3 = st.columns([5, 1, 1])
        with col_r1:
            rationale_input = st.text_input(
                "reason",
                key="rationale_input",
                placeholder="e.g. Company too small, wrong industry, great platform team...",
                label_visibility="collapsed",
            )
        with col_r2:
            if st.button("Send", key="rationale_submit", type="primary", use_container_width=True):
                if rationale_input.strip():
                    api_client.record_preference_signal(
                        url=pending["url"],
                        title=pending["title"],
                        company=pending["company"],
                        action=pending["action"],
                        rationale=rationale_input.strip(),
                        attributes=pending.get("attributes", {}),
                    )
                st.session_state["pending_rationale"] = None
                st.rerun()
        with col_r3:
            if st.button("Skip", key="rationale_skip", use_container_width=True):
                st.session_state["pending_rationale"] = None
                st.rerun()
        st.divider()

    # ── Agent Insights ────────────────────────────────────────────────────────
    try:
        agent_state = api_client.get_agent_state()
        signal_count = agent_state.get("signal_count", 0)
        confidence = int(agent_state.get("confidence", 0) * 100)
        rules = agent_state.get("learned_rules", [])
        suggestions = agent_state.get("pending_suggestions", [])
        derive_threshold = agent_state.get("derive_threshold", 5)

        expander_label = (
            f"🤖 Agent Insights — {signal_count} signals · {confidence}% confidence"
            + (f" · {len(suggestions)} suggestion{'s' if len(suggestions)!=1 else ''}" if suggestions else "")
        )
        with st.expander(expander_label, expanded=bool(suggestions)):
            col_ag1, col_ag2, col_ag3 = st.columns(3)
            col_ag1.metric("Signals", signal_count)
            col_ag2.metric("Confidence", f"{confidence}%")
            col_ag3.metric("Rules", len(rules))

            if rules:
                st.markdown("**What I've learned about your preferences:**")
                for rule in rules:
                    st.write(f"• {rule}")
            else:
                remaining = max(0, derive_threshold - signal_count)
                msg = (
                    f"Track or discard {remaining} more job{'s' if remaining!=1 else ''} to begin preference learning."
                    if remaining > 0
                    else "Ready to derive rules — click the button below."
                )
                st.caption(msg)

            if suggestions:
                st.markdown("**Suggestions:**")
                for sug in suggestions:
                    scol1, scol2, scol3 = st.columns([6, 1, 1])
                    with scol1:
                        st.write(f"💡 **{sug['text']}**")
                        st.caption(sug.get("evidence", ""))
                    with scol2:
                        if st.button("Apply", key=f"sug_apply_{sug['id']}", type="primary"):
                            if api_client.apply_agent_suggestion(sug["id"]):
                                st.success("Applied!")
                                st.rerun()
                    with scol3:
                        if st.button("Dismiss", key=f"sug_dismiss_{sug['id']}"):
                            api_client.dismiss_agent_suggestion(sug["id"])
                            st.rerun()

            if st.button("🔍 Derive rules now", key="derive_rules_btn"):
                with st.spinner("Analysing your preferences..."):
                    result = api_client.trigger_derive()
                st.success(
                    f"Derived {len(result.get('rules', []))} rules, "
                    f"{result.get('new_suggestions', 0)} new suggestion(s)"
                )
                st.rerun()
    except Exception:
        pass  # agent unavailable — don't block the rest of the tab

    col_f1, col_f2 = st.columns(2)
    with col_f1:
        filter_track = st.selectbox(
            "Filter by track",
            options=["all"] + list(TRACKS.keys()),
            format_func=lambda k: "All tracks" if k == "all" else TRACKS[k],
        )
    with col_f2:
        result_limit = st.number_input("Max results", min_value=5, max_value=100, value=20)

    st.button("🔄 Refresh")

    track_param = None if filter_track == "all" else filter_track
    try:
        runs = api_client.get_results(track=track_param, limit=int(result_limit))
    except Exception:
        runs = []
        st.warning("Could not load results — is the API running?")

    # Load tracked URLs once — used to show button state.
    # _tracked_urls: any tracked job (to disable Save)
    # _applied_urls: jobs with status "applied" or beyond (to disable Mark Applied)
    try:
        _all_tracked = api_client.get_tracked_jobs()
        _tracked_urls = {j["url"] for j in _all_tracked}
        _APPLIED_STATUSES = {"applied", "phone_screen", "interview", "offer", "rejected", "passed"}
        _applied_urls = {j["url"] for j in _all_tracked if j.get("status") in _APPLIED_STATUSES}
    except Exception:
        _tracked_urls = set()
        _applied_urls = set()

    if not runs:
        st.info("No results yet. Run a job search first.")
    else:
        for run in runs:
            track_label = TRACKS.get(run.get("track", ""), run.get("track", ""))
            st.subheader(f"Run: {run.get('run_id')} — {track_label}")
            st.caption(
                f"Triggered by: {run.get('triggered_by')} · "
                f"Completed: {run.get('completed_at', '')}"
            )
            jobs = run.get("jobs", [])
            skipped = run.get("skipped", [])

            filtered_jobs = skipped

            col_kept, col_skipped = st.columns(2)

            with col_kept:
                st.markdown(f"**✅ Kept ({len(jobs)}) — sorted by profile score**")
                if not jobs:
                    st.write("_No matching jobs._")

                for job in jobs:
                    fit = job.get("fit_score", 0)
                    prof = job.get("profile_score", 0)
                    fit_badge = f"🟢 {fit}" if fit >= 75 else f"🟡 {fit}" if fit >= 50 else f"🔴 {fit}"
                    prof_badge = (f"🟢 {prof}" if prof >= 75 else f"🟡 {prof}" if prof >= 50 else f"🔴 {prof}") if prof else ""
                    score_line = f"🔑 {fit_badge}/100"
                    if prof_badge:
                        score_line += f"  👤 {prof_badge}/100"

                    job_key = f"{run.get('run_id')}_{job.get('track', '')}_{job.get('url', job.get('title'))}"

                    seen_tag = "  👀 _Seen before_" if job.get("previously_shown") else ""
                    conn_tag = "  ⚡ _Connection_" if job.get("has_connection") else ""
                    _seniority = job.get("seniority_level", "")
                    _SENIORITY_ICONS = {"VP": "🏆 VP", "Senior Director": "🎯 Sr.Dir", "Director": "📋 Dir"}
                    seniority_tag = f"  {_SENIORITY_ICONS[_seniority]}" if _seniority in _SENIORITY_ICONS else ""
                    _job_url = job.get("url", "")
                    is_tracked = _job_url in _tracked_urls    # already in pipeline (any status)
                    is_applied = _job_url in _applied_urls    # already marked applied or beyond
                    star_tag = "  ⭐" if job.get("company", "").lower() in _target_company_names else ""

                    # OSS data framework detection
                    _oss = _oss_signal(job.get("title", ""), job.get("description", ""))
                    oss_tag = "  🧊" if _oss else ""

                    # Industry + location priority badges
                    _IND_ICONS = {1: "🛡️", 2: "🔐", 3: "📊", 4: "💻", 5: "🏭"}
                    _LOC_ICONS = {1: "🌉", 2: "🌊", 3: "🇺🇸"}
                    ind_p = job.get("industry_priority", 5)
                    loc_p = job.get("location_priority", 3)
                    ind_badge = f"{_IND_ICONS.get(ind_p,'🏭')} P{ind_p} {job.get('industry_label','Other')}"
                    loc_badge = f"{_LOC_ICONS.get(loc_p,'🇺🇸')} P{loc_p} {job.get('location_label','US')}"

                    with st.expander(
                        f"{score_line}  **{job.get('title')}** — {job.get('company')}{seniority_tag}{star_tag}{oss_tag}{conn_tag}{seen_tag}",
                        expanded=False,
                    ):
                        # OSS data framework highlight
                        if _oss:
                            st.markdown(
                                "🧊 **OSS Data:** &nbsp;" + "&nbsp;&nbsp;".join(f"`{f}`" for f in _oss),
                                unsafe_allow_html=True,
                            )
                        # Priority badges row
                        badge_line = f"`{ind_badge}`&nbsp;&nbsp;`{loc_badge}`"
                        contacts = job.get("connection_contacts", [])
                        if contacts:
                            n = len(contacts)
                            badge_line += f"&nbsp;&nbsp;`🤝 {n} connection{'s' if n>1 else ''}`"
                        st.markdown(badge_line)
                        if contacts:
                            st.markdown(
                                f'<span class="conn-badge">⚡ YOU HAVE A CONNECTION HERE</span>',
                                unsafe_allow_html=True,
                            )

                        # Connection contacts list
                        if contacts:
                            with st.expander(f"🤝 Your connections at {job.get('company')} ({len(contacts)})", expanded=True):
                                for c in contacts[:10]:
                                    st.write(f"• {c}")
                                if len(contacts) > 10:
                                    st.caption(f"…and {len(contacts)-10} more")

                        # Meta row: location · posted · company size
                        meta_parts = [f"📍 {job.get('location', '—')}", f"Posted: {job.get('posted_date', '—')}"]
                        if job.get("company_size"):
                            meta_parts.append(f"🏢 {job['company_size']}")
                        st.write("  ·  ".join(meta_parts))

                        sc1, sc2 = st.columns(2)
                        with sc1:
                            if job.get("score_rationale"):
                                st.info(f"🔑 **Keyword match:** {job['score_rationale']}")
                        with sc2:
                            if job.get("profile_rationale"):
                                st.info(f"👤 **Profile match:** {job['profile_rationale']}")
                        if job.get("description"):
                            with st.expander("📄 Job Description", expanded=False):
                                st.write(job["description"])
                        if job.get("url"):
                            st.link_button("View on LinkedIn ↗", job["url"])

                        col_save, col_apply, col_discard = st.columns(3)
                        with col_save:
                            if is_tracked:
                                st.button("📋 Saved", key=f"save_{job_key}", disabled=True, use_container_width=True)
                            else:
                                if st.button("📋 Save", key=f"save_{job_key}", use_container_width=True,
                                             help="Add to pipeline at 'To Apply' stage"):
                                    resp = api_client.track_job_and_signal({
                                        **job,
                                        "run_id": run.get("run_id"),
                                        "status": "to_apply",
                                    })
                                    if resp.get("status") in ("added", "ok") or resp.get("status") is None:
                                        st.rerun()
                        with col_apply:
                            if is_applied:
                                st.button("✅ Applied", key=f"apply_{job_key}", disabled=True, use_container_width=True)
                            else:
                                if st.button("✅ Mark Applied", key=f"apply_{job_key}", use_container_width=True,
                                             help="Record that you already applied"):
                                    resp = api_client.track_job_and_signal({
                                        **job,
                                        "run_id": run.get("run_id"),
                                        "status": "applied",
                                    })
                                    if resp.get("status") in ("added", "ok") or resp.get("status") is None:
                                        agent_info = resp.get("agent", {})
                                        if agent_info.get("ask"):
                                            st.session_state["pending_rationale"] = {
                                                "url": job.get("url", ""),
                                                "title": job.get("title", ""),
                                                "company": job.get("company", ""),
                                                "action": "tracked",
                                                "question": agent_info.get("question", ""),
                                                "attributes": {
                                                    "fit_score": job.get("fit_score", 0),
                                                    "profile_score": job.get("profile_score", 0),
                                                    "industry_label": job.get("industry_label", ""),
                                                    "location_label": job.get("location_label", ""),
                                                    "company_size": job.get("company_size", ""),
                                                    "has_connection": job.get("has_connection", False),
                                                    "track": job.get("track", ""),
                                                },
                                            }
                                        st.rerun()
                        with col_discard:
                            if st.button("🗑 Discard", key=f"discard_{job_key}", use_container_width=True):
                                resp = api_client.discard_job_with_metadata({
                                    "url": job.get("url", ""),
                                    "title": job.get("title", ""),
                                    "company": job.get("company", ""),
                                    "fit_score": job.get("fit_score", 0),
                                    "profile_score": job.get("profile_score", 0),
                                    "industry_label": job.get("industry_label", ""),
                                    "location_label": job.get("location_label", ""),
                                    "company_size": job.get("company_size", ""),
                                    "has_connection": job.get("has_connection", False),
                                    "track": job.get("track", ""),
                                })
                                agent_info = resp.get("agent", {})
                                if agent_info.get("ask"):
                                    st.session_state["pending_rationale"] = {
                                        "url": job.get("url", ""),
                                        "title": job.get("title", ""),
                                        "company": job.get("company", ""),
                                        "action": "discarded",
                                        "question": agent_info.get("question", ""),
                                        "attributes": {
                                            "fit_score": job.get("fit_score", 0),
                                            "profile_score": job.get("profile_score", 0),
                                            "industry_label": job.get("industry_label", ""),
                                            "location_label": job.get("location_label", ""),
                                            "company_size": job.get("company_size", ""),
                                            "has_connection": job.get("has_connection", False),
                                            "track": job.get("track", ""),
                                        },
                                    }
                                st.rerun()

            with col_skipped:
                st.markdown(f"**❌ Filtered out ({len(filtered_jobs)})**")
                if not filtered_jobs:
                    st.write("_Nothing filtered._")
                for s in filtered_jobs:
                    reason = s.get("reason", "No reason recorded")
                    reason_lo = reason.lower()
                    if "ic role" in reason_lo or "individual contributor" in reason_lo:
                        badge = "👤 IC role"
                    elif "citizenship" in reason_lo or "clearance" in reason_lo or "authorized" in reason_lo:
                        badge = "🛡️ Citizenship / clearance"
                    elif "domain" in reason_lo or "experience" in reason_lo:
                        badge = "🏭 Domain expertise"
                    elif "fit score" in reason_lo or "score too low" in reason_lo:
                        badge = "📉 Low fit score"
                    elif "no job description" in reason_lo or "blocked" in reason_lo:
                        badge = "🔒 No description"
                    elif "title contains" in reason_lo:
                        badge = "🏷️ Title filter"
                    else:
                        badge = "🚫 Filtered"
                    with st.expander(f"`{badge}` {s.get('title')} — {s.get('company')}"):
                        st.caption(reason)
                        if s.get("url"):
                            st.link_button("View on LinkedIn", s["url"])

            st.divider()


# ── Tab 4: Tracking ───────────────────────────────────────────────────────────
with tab_tracking:
    st.header("📌 Application Tracking")

    # Auto-discard jobs from runs older than 7 days that were never acted on
    api_client.auto_discard_old(max_age_days=7)

    col_th1, col_th2 = st.columns([3, 1])
    with col_th2:
        st.write("")
        st.button("🔄 Refresh", key="refresh_tracking")

    try:
        tracked = api_client.get_tracked_jobs()
    except Exception:
        tracked = []
        st.warning("Could not load tracking — is the API running?")

    if not tracked:
        st.info("No tracked jobs yet — hit ✅ Apply on jobs in the Results tab.")
    else:
        from collections import Counter

        # Normalise "new" (legacy) to "to_apply"
        for j in tracked:
            if j.get("status") == "new":
                j["status"] = "to_apply"

        just_tracked = st.session_state.get("just_tracked_urls", set())

        # Pipeline sections
        SECTIONS = [
            ("📋 To Apply",    ["to_apply"]),
            ("✉️ Applied",     ["applied"]),
            ("📞 In Progress", ["phone_screen", "interview"]),
            ("✅ Done",        ["offer", "rejected", "passed"]),
        ]

        PIPELINE_STATUSES = ["to_apply", "applied", "phone_screen", "interview", "offer", "rejected", "passed"]

        # Summary bar
        counts = Counter(j.get("status", "to_apply") for j in tracked)
        cols = st.columns(4)
        for i, (label, statuses) in enumerate(SECTIONS):
            total = sum(counts.get(s, 0) for s in statuses)
            cols[i].metric(label, total)

        st.divider()

        def _render_job_card(job, expanded=False, idx=0):
            # idx included in every key — prevents StreamlitDuplicateElementKey
            # if the same URL somehow appears in multiple sections
            k = f"{idx}_{job.get('url', job.get('title', str(idx)))}"
            fit = job.get("fit_score", 0)
            prof = job.get("profile_score", 0)
            fit_b = f"🟢 {fit}" if fit >= 75 else f"🟡 {fit}" if fit >= 50 else f"🔴 {fit}"
            prof_b = (f"🟢 {prof}" if prof >= 75 else f"🟡 {prof}" if prof >= 50 else f"🔴 {prof}") if prof else ""
            score_tag = f"🔑 {fit_b}/100" + (f"  👤 {prof_b}/100" if prof_b else "")
            conn_tag = "  🤝" if job.get("has_connection") else ""
            current_status = job.get("status", "to_apply")

            # OSS data framework detection
            _t_oss = _oss_signal(job.get("title", ""), job.get("description", ""))
            oss_tag = "  🧊" if _t_oss else ""

            with st.expander(
                f"**{job.get('title')}** — {job.get('company')}  ·  {score_tag}{conn_tag}{oss_tag}",
                expanded=expanded,
            ):
                # OSS framework highlight (inside card)
                if _t_oss:
                    st.markdown(
                        "🧊 **OSS Data:** &nbsp;" + "&nbsp;&nbsp;".join(f"`{f}`" for f in _t_oss),
                        unsafe_allow_html=True,
                    )

                col_a, col_b = st.columns([2, 3])
                with col_a:
                    st.write(f"📍 {job.get('location', '—')}")
                    if job.get("company_size"):
                        st.write(f"🏢 {job['company_size']}")
                    st.write(f"🏷 Track: {TRACKS.get(job.get('track', ''), job.get('track', ''))}")
                    st.write(f"📅 Added: {job.get('added_at', '')[:10]}")
                    # Connections
                    t_contacts = job.get("connection_contacts", [])
                    if t_contacts:
                        st.markdown(f"**🤝 Your connections ({len(t_contacts)}):**")
                        for c in t_contacts[:5]:
                            st.write(f"• {c}")
                        if len(t_contacts) > 5:
                            st.caption(f"…and {len(t_contacts)-5} more")
                    if job.get("score_rationale"):
                        st.info(f"🔑 **Keyword:** {job['score_rationale']}")
                    if job.get("profile_rationale"):
                        st.info(f"👤 **Profile:** {job['profile_rationale']}")
                    if job.get("description"):
                        with st.expander("📄 Job Description", expanded=False):
                            st.write(job["description"])
                    if job.get("url"):
                        st.link_button("View on LinkedIn ↗", job["url"])

                with col_b:
                    # Quick action buttons for To Apply section
                    if current_status == "to_apply":
                        qcol1, qcol2 = st.columns(2)
                        with qcol1:
                            if st.button("✉️ Mark Applied", key=f"mark_applied_{k}", use_container_width=True):
                                api_client.update_tracked_job(url=job["url"], status="applied")
                                st.rerun()
                        with qcol2:
                            if st.button("🗑 Remove", key=f"rm_{k}", use_container_width=True):
                                api_client.remove_tracked_job(job["url"])
                                st.rerun()

                    new_status = st.selectbox(
                        "Status",
                        options=PIPELINE_STATUSES,
                        format_func=lambda s: STATUS_LABELS.get(s, s),
                        index=PIPELINE_STATUSES.index(current_status) if current_status in PIPELINE_STATUSES else 0,
                        key=f"status_{k}",
                    )
                    new_notes = st.text_area(
                        "Notes",
                        value=job.get("notes", ""),
                        height=80,
                        key=f"notes_{k}",
                    )
                    scol1, scol2 = st.columns(2)
                    with scol1:
                        if st.button("💾 Save", key=f"save_{k}", use_container_width=True):
                            api_client.update_tracked_job(url=job["url"], status=new_status, notes=new_notes)
                            st.rerun()
                    with scol2:
                        if current_status != "to_apply":  # already shown above for to_apply
                            if st.button("🗑 Remove", key=f"remove_{k}", use_container_width=True):
                                api_client.remove_tracked_job(job["url"])
                                st.rerun()

        global_idx = 0
        for section_label, section_statuses in SECTIONS:
            section_jobs = [j for j in tracked if j.get("status") in section_statuses]
            if not section_jobs:
                continue
            st.subheader(f"{section_label} ({len(section_jobs)})")
            for job in section_jobs:
                is_new = job.get("url") in just_tracked
                _render_job_card(job, expanded=is_new, idx=global_idx)
                global_idx += 1
            st.divider()

        # Clear the just-tracked highlight after rendering
        st.session_state["just_tracked_urls"] = set()


# ── Tab 5: Companies ──────────────────────────────────────────────────────────
with tab_companies:
    st.header("🏢 Target Companies")
    st.caption(
        "Companies you're actively interested in. Jobs from these companies are marked ⭐ in Results. "
        "Scraped less frequently than the main LinkedIn feed."
    )

    # ── Load companies ────────────────────────────────────────────────────────
    try:
        companies = api_client.get_companies()
    except Exception as _e:
        st.error(f"Could not load companies: {_e}")
        companies = []

    # ── Global frequency control ──────────────────────────────────────────────
    freq_val = companies[0].get("scrape_frequency_days", 7) if companies else 7
    col_freq1, col_freq2 = st.columns([2, 4])
    with col_freq1:
        new_freq = st.number_input(
            "Check every N days", min_value=1, max_value=90,
            value=int(freq_val),
            help="How often to scrape these companies' job boards (independent of main daily run)"
        )
        if st.button("💾 Save Frequency"):
            if api_client.update_scrape_frequency(int(new_freq)):
                st.success(f"Frequency updated to every {new_freq} day(s)")
                st.rerun()

    st.divider()

    # ── Summary metrics ───────────────────────────────────────────────────────
    total    = len(companies)
    enabled  = sum(1 for c in companies if c.get("enabled"))
    high_pri = sum(1 for c in companies if c.get("priority") == "high" and c.get("enabled"))
    mc1, mc2, mc3 = st.columns(3)
    mc1.metric("Total Companies", total)
    mc2.metric("Enabled", enabled)
    mc3.metric("High Priority", high_pri)

    st.divider()

    # ── Add new company ───────────────────────────────────────────────────────
    with st.expander("➕ Add New Company", expanded=False):
        col_a1, col_a2 = st.columns(2)
        with col_a1:
            new_name     = st.text_input("Company Name *")
            new_cat      = st.selectbox("Category", ["security", "data-ai", "saas", "other"])
            new_subcat   = st.text_input("Subcategory (e.g. IAM, SASE, XDR)")
        with col_a2:
            new_url      = st.text_input("Career Page URL")
            new_priority = st.selectbox("Priority", ["high", "medium", "low"])
            new_enabled  = st.checkbox("Enabled", value=True)

        if st.button("Add Company", type="primary"):
            if not new_name.strip():
                st.error("Company name is required.")
            else:
                result = api_client.add_company({
                    "name":        new_name.strip(),
                    "category":    new_cat,
                    "subcategory": new_subcat.strip(),
                    "career_url":  new_url.strip(),
                    "priority":    new_priority,
                    "enabled":     new_enabled,
                })
                if result:
                    st.success(f"Added {new_name}")
                    st.rerun()
                else:
                    st.error("Failed to add — company may already exist.")

    st.divider()

    # ── Company list grouped by category ─────────────────────────────────────
    PRIORITY_ORDER = {"high": 0, "medium": 1, "low": 2}
    CATEGORY_ICONS = {"security": "🛡️", "data-ai": "📊", "saas": "💻", "other": "🏭"}

    # Group by category
    from collections import defaultdict
    by_cat = defaultdict(list)
    for c in sorted(companies, key=lambda x: (PRIORITY_ORDER.get(x.get("priority", "low"), 2), x["name"])):
        by_cat[c.get("category", "other")].append(c)

    # Filter controls
    filter_col1, filter_col2 = st.columns([2, 2])
    with filter_col1:
        show_disabled = st.checkbox("Show disabled companies", value=False)
    with filter_col2:
        cat_filter = st.selectbox(
            "Filter by category",
            ["All"] + sorted(by_cat.keys()),
            label_visibility="collapsed",
        )

    for category, cat_companies in sorted(by_cat.items()):
        if cat_filter != "All" and category != cat_filter:
            continue
        visible = [c for c in cat_companies if show_disabled or c.get("enabled")]
        if not visible:
            continue

        icon = CATEGORY_ICONS.get(category, "🏭")
        st.subheader(f"{icon} {category.title()} ({len(visible)})")

        for company in visible:
            name        = company["name"]
            enabled_now = company.get("enabled", True)
            priority    = company.get("priority", "medium")
            subcat      = company.get("subcategory", "")
            career_url  = company.get("career_url", "")
            last_scraped= company.get("last_scraped")

            pri_color = "🟢" if priority == "high" else "🟡" if priority == "medium" else "🔴"
            status_icon = "✅" if enabled_now else "⏸️"

            col_c1, col_c2, col_c3, col_c4 = st.columns([3, 1, 1, 1])
            with col_c1:
                label = f"{status_icon} **{name}**"
                if subcat:
                    label += f" `{subcat}`"
                if career_url:
                    label += f"  [↗]({career_url})"
                st.markdown(label)
                if last_scraped:
                    st.caption(f"Last checked: {last_scraped[:10]}")
                else:
                    st.caption("Never checked")
            with col_c2:
                st.markdown(f"{pri_color} {priority.title()}")
            with col_c3:
                btn_label = "Disable" if enabled_now else "Enable"
                if st.button(btn_label, key=f"toggle_{name}"):
                    api_client.toggle_company(name, not enabled_now)
                    st.rerun()
            with col_c4:
                if st.button("🗑️", key=f"del_{name}", help=f"Remove {name}"):
                    if api_client.delete_company(name):
                        st.success(f"Removed {name}")
                        st.rerun()
                    else:
                        st.error("Could not remove.")

        st.divider()


# ── Tab 6: Logs ───────────────────────────────────────────────────────────────
with tab_logs:
    st.header("Run Logs")

    try:
        runs = api_client.get_results(limit=20)
        run_ids = [r["run_id"] for r in runs] if runs else []
    except Exception:
        run_ids = []

    log_col1, log_col2 = st.columns([2, 1])
    with log_col1:
        selected_log_run = st.selectbox(
            "Select run",
            options=["latest"] + run_ids,
        )
    with log_col2:
        st.write("")  # spacer
        load_logs = st.button("🔄 Load Logs")

    try:
        logs = api_client.get_logs(selected_log_run)
    except Exception:
        logs = {"events": [], "llm": [], "debug": []}

    col_ev, col_llm, col_dbg = st.columns(3)
    with col_ev:
        st.subheader("📋 Run Events")
        st.text_area(
            "events",
            value="\n".join(logs.get("events", [])) or "(no events yet)",
            height=400,
            label_visibility="collapsed",
        )
    with col_llm:
        st.subheader("🤖 LLM Decisions")
        st.text_area(
            "llm",
            value="\n".join(logs.get("llm", [])) or "(no LLM decisions yet)",
            height=400,
            label_visibility="collapsed",
        )
    with col_dbg:
        st.subheader("🔍 Full Debug")
        st.text_area(
            "debug",
            value="\n".join(logs.get("debug", [])) or "(no debug logs yet)",
            height=400,
            label_visibility="collapsed",
        )

    # Screenshots
    st.divider()
    st.subheader("📸 Screenshots")

    if selected_log_run and selected_log_run != "latest":
        screenshot_dir = Path(__file__).parent.parent / "data" / "screenshots" / selected_log_run
    else:
        base = Path(__file__).parent.parent / "data" / "screenshots"
        dirs = sorted(base.glob("*/"), reverse=True) if base.exists() else []
        screenshot_dir = dirs[0] if dirs else Path("/nonexistent")

    if screenshot_dir.exists():
        imgs = sorted(screenshot_dir.glob("*.png"))
        if imgs:
            cols = st.columns(min(len(imgs), 4))
            for i, img_path in enumerate(imgs[:8]):
                with cols[i % min(len(imgs), 4)]:
                    st.image(str(img_path), caption=img_path.stem, use_column_width=True)
        else:
            st.info("No screenshots for this run.")
    else:
        st.info("No screenshots yet — screenshots are captured during live job searches.")

"""GROWTH INSIGHTS - turns scraped competitor metadata into optimization tips.

Methodology:
  - Analysis is SEGMENTED into Shorts (<=60s) vs long-form, because they are
    different games with different packaging rules - and a winners pool that
    is 90% Shorts would otherwise disguise Shorts culture as general advice.
  - Within each segment, the top quartile by view velocity ("winners") is
    compared against the rest. Verdicts are suppressed when the difference
    is within sampling noise for the segment size.
  - Weekday timing is reported as winner-vs-rest LIFT, not raw counts -
    raw counts only reflect when people happen to upload.

Pure functions, no API calls - operates on the rows collected by discover.py.
"""
import re
import statistics
from collections import Counter
from datetime import datetime

_QUESTION_WORDS = ("why ", "how ", "what ", "who ", "can ", "did ", "is ", "does ")


def _pct(part, whole):
    return round(part / whole * 100) if whole else 0


def _title_features(title: str) -> dict:
    t = title.strip()
    words = t.split()
    return {
        "chars": len(t),
        "words": len(words),
        "has_number": bool(re.search(r"\d", t)),
        "is_question": t.lower().startswith(_QUESTION_WORDS) or t.endswith("?"),
        "has_caps_word": any(w.isupper() and len(w) >= 3 for w in words),
        "has_vs": bool(re.search(r"\bvs\.?\b", t, re.I)),
        "has_explained": bool(re.search(r"\bexplained\b", t, re.I)),
        "has_bracket": ("(" in t or "[" in t),
        "has_hashtag": "#" in t,
    }


_FEATURE_LABELS = {
    "is_question": "Question hook (Why/How/...?)",
    "has_explained": "\"EXPLAINED\" style",
    "has_vs": "X vs Y matchup",
    "has_caps_word": "ALL-CAPS emphasis word",
    "has_number": "Contains a number",
    "has_hashtag": "Hashtag in title",
    "has_bracket": "Brackets/parentheses",
}


def _duration_bucket(sec: int) -> str:
    if sec <= 60:
        return "Short (<=60s)"
    if sec <= 300:
        return "1-5 min"
    if sec <= 900:
        return "5-15 min"
    if sec <= 1800:
        return "15-30 min"
    return "30+ min"


def _avg(rows, key):
    vals = [r[key] for r in rows if isinstance(r.get(key), (int, float))]
    return round(statistics.mean(vals), 1) if vals else 0


def _segment_panel(name, rows, add):
    """Winner-vs-rest pattern analysis for one format segment."""
    add(f"### {name} — {len(rows)} videos")
    add("")
    if len(rows) < 12:
        add(f"_Not enough {name.lower()} in the sample to compare patterns "
            "reliably (need 12+). Widen the window or add keywords._")
        add("")
        return

    ranked = sorted(rows, key=lambda r: r["views_per_day"], reverse=True)
    q = max(len(ranked) // 4, 3)
    winners, rest = ranked[:q], ranked[q:]
    # noise guard: small segments need a bigger gap before we call a verdict
    min_gap = 15 if len(rows) < 60 else 10

    def feat_rate(rs, key):
        return _pct(sum(1 for r in rs if _title_features(r["title"])[key]), len(rs))

    add(f"Winners = top {len(winners)} by views/day vs the remaining {len(rest)}. "
        f"Verdicts require a ≥{min_gap} percentage-point gap — smaller gaps are "
        "sampling noise, not signal.")
    add("")
    add("| Pattern | Winners | Rest | Verdict |")
    add("|---|---|---|---|")
    for key, label in _FEATURE_LABELS.items():
        w, r = feat_rate(winners, key), feat_rate(rest, key)
        verdict = ("**Use it**" if w - r >= min_gap else
                   "Avoid" if r - w >= min_gap else "—")
        add(f"| {label} | {w}% | {r}% | {verdict} |")
    w_words = round(statistics.mean(
        _title_features(r["title"])["words"] for r in winners), 1)
    add("")
    add(f"- Winning titles average **{w_words} words**.")
    add(f"- Engagement benchmark: winners **{_avg(winners, 'engagement_%')}%**, "
        f"rest {_avg(rest, 'engagement_%')}% (likes+comments/views).")

    # tags among winners
    win_tags = Counter()
    for r in winners:
        for t in (r.get("tags") or "").split("; "):
            if t:
                win_tags[t.lower()] += 1
    if win_tags:
        top_tags = ", ".join(f"`{t}` ({c})" for t, c in win_tags.most_common(10))
        add(f"- Winner tags: {top_tags}")
    add("")


def _weekday_lift(rows, add):
    """Publish-day analysis as winner-vs-rest lift, not raw counts."""
    ranked = sorted(rows, key=lambda r: r["views_per_day"], reverse=True)
    q = max(len(ranked) // 4, 3)
    winners, rest = ranked[:q], ranked[q:]

    def day_share(rs):
        c = Counter()
        for r in rs:
            try:
                c[datetime.strptime(r["published"], "%Y-%m-%d").strftime("%A")] += 1
            except (ValueError, TypeError):
                pass
        n = sum(c.values()) or 1
        return {d: v / n for d, v in c.items()}, c

    w_share, w_count = day_share(winners)
    r_share, _ = day_share(rest)
    lifts = []
    for d, ws in w_share.items():
        rs = r_share.get(d, 0)
        if w_count[d] >= 3 and rs > 0 and ws / rs >= 1.3:
            lifts.append((d, ws / rs, w_count[d]))
    lifts.sort(key=lambda x: -x[1])
    if lifts:
        add("- Days where winners are over-represented vs the rest "
            "(≥1.3x lift, ≥3 winners):")
        for d, lift, n in lifts[:3]:
            add(f"  - **{d}**: {lift:.1f}x lift ({n} winners)")
    else:
        add("- No publish day shows a meaningful winner lift in this sample — "
            "upload timing is not a differentiator here; spend the effort on "
            "packaging instead.")


def generate_insights(video_rows, hype_rows, channel_rows, months, now) -> str:
    """Return a markdown report of growth tips derived from the data."""
    if len(video_rows) < 8:
        return "# Growth insights\n\nNot enough videos collected to derive patterns.\n"

    measured = sum(1 for r in video_rows if r.get("velocity_type") == "measured")
    shorts = [r for r in video_rows if r.get("is_short") == "yes"]
    longform = [r for r in video_rows if r.get("is_short") != "yes"]

    lines = []
    add = lines.append
    add(f"# Growth strategy insights — last {months} months")
    add(f"_Generated {now.strftime('%Y-%m-%d %H:%M UTC')} from "
        f"{len(video_rows)} competitor videos across {len(channel_rows)} channels. "
        f"{measured} videos have measured (scan-to-scan) velocity; the rest are "
        "lifetime estimates._")
    add("")

    add("## 1. Title packaging — by format")
    add("")
    add("Shorts and long-form play by different rules, so they are analyzed "
        "separately:")
    add("")
    _segment_panel("Shorts (<=60s)", shorts, add)
    _segment_panel("Long-form (>60s)", longform, add)

    add("## 2. Format & duration")
    add("")
    total = len(video_rows)
    add(f"- Sample split: **{_pct(len(shorts), total)}% Shorts / "
        f"{_pct(len(longform), total)}% long-form**.")
    bucket_vel = {}
    for b in {"Short (<=60s)", "1-5 min", "5-15 min", "15-30 min", "30+ min"}:
        vels = [r["views_per_day"] for r in video_rows
                if _duration_bucket(r["duration_sec"]) == b]
        if len(vels) >= 3:
            bucket_vel[b] = (round(statistics.median(vels)), len(vels))
    if bucket_vel:
        add("- Median views/day by duration bucket (sample size in parens):")
        for b, (vel, n) in sorted(bucket_vel.items(), key=lambda x: -x[1][0]):
            add(f"  - {b}: **{vel:,}/day** ({n} videos)")
    add("")

    add("## 3. Topics to ride right now")
    add("")
    micro = [h for h in hype_rows if h["status"].startswith("MICRO-HYPE")]
    heating = [h for h in hype_rows if h["status"].startswith("HEATING")]
    steady = [h for h in hype_rows if h["status"].startswith("STEADY")]
    if micro:
        add("**Micro-hype topics** — most of their momentum comes from videos "
            "under 30 days old. Underserved AND spiking; make these NOW:")
        for h in micro[:6]:
            add(f"- **{h['topic']}** — {h['videos']} videos pulling "
                f"{h['total_views_per_day']:,} combined views/day, "
                f"{h['fresh_velocity_share_%']}% of it from fresh uploads "
                f"(confidence: {h.get('confidence', '?')}). "
                f"Top: \"{h['top_video']}\"")
        add("")
    if heating:
        add("**Heating up** — big topics with strong fresh momentum "
            "(more competition, but the audience is actively searching):")
        for h in heating[:6]:
            add(f"- **{h['topic']}** — {h['videos']} videos, "
                f"{h['total_views_per_day']:,} combined views/day "
                f"({h['fresh_velocity_share_%']}% fresh)")
        add("")
    if not micro and not heating:
        add("- No clear micro-hype detected this scan — lean on steady topics below.")
        add("")
    if steady:
        add("Steady/evergreen topics (reliable baseline views between hype waves):")
        for h in steady[:6]:
            add(f"- **{h['topic']}** — {h['videos']} videos, "
                f"{h['total_views_per_day']:,} combined views/day")
    add("")

    add("## 4. Timing")
    add("")
    _weekday_lift(video_rows, add)
    add("")

    add("## 5. Study list — reverse-engineer these")
    add("")
    add("Highest-velocity videos right now (Δ = measured between scans, "
        "~ = lifetime estimate):")
    add("")
    add("| Views/day | Age | Title | URL | Thumbnail |")
    add("|---|---|---|---|---|")
    ranked = sorted(video_rows, key=lambda r: r["views_per_day"], reverse=True)
    for r in ranked[:10]:
        mark = "Δ" if r.get("velocity_type") == "measured" else "~"
        add(f"| {mark}{r['views_per_day']:,.0f} | {r['age_days']}d "
            f"| {r['title'][:60].replace('|', '/')} "
            f"| {r['video_url']} | {r['thumbnail_url']} |")
    add("")
    add("_Open the thumbnail URLs side by side and note the shared visual "
        "language (face close-ups, palette, big 2-4 word text)._")
    add("")
    return "\n".join(lines)

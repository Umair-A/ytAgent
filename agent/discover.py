"""INTEL ENGINE - competitive intelligence for a YouTube niche.

Built for niche channels (e.g. Invincible narration/lore) that need to know:
  1. WHICH competitor channels are actively publishing and actually pulling
     views right now (ranked by upload frequency + recent VIEW VELOCITY +
     niche relevance, not vanity subscriber counts).
  2. WHICH videos from the last N months are over-performing.
  3. WHICH topics/characters/arcs are in a micro-hype right now.
  4. WHAT metadata patterns the winners share (see agent/insights.py).

Methodology notes:
  - VELOCITY: when a video was seen in a previous scan, velocity is MEASURED:
    (views_now - views_then) / days_between  -- true current momentum.
    First-seen videos fall back to the lifetime average views/age (flagged
    "estimated"), which overstates old videos. Snapshots live in agent.db.
  - SAMPLING: each keyword is searched three ways (viewCount, date,
    relevance) so the sample contains fresh and typical videos, not only
    mega-viral ones. Rows carry `found_via` so reports can tell them apart.
  - TOPICS: entity matches are persisted per video at scan time, and only
    count when the video also mentions an Invincible anchor term - a video
    titled just "Amber" is not Invincible content.

Usage:
  python main.py discover                          # NICHE_KEYWORDS + INTEL_MONTHS from .env
  python main.py discover --months 3               # override window
  python main.py discover omni-man thragg --months 2
"""
import csv
import logging
import math
import re
import statistics
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

from googleapiclient.discovery import build

import config
from agent.database import get_session, VideoSnapshot
from agent.insights import generate_insights

log = logging.getLogger("discover")

RESEARCH_DIR = config.BASE_DIR / "research"
RESEARCH_DIR.mkdir(exist_ok=True)

# Search each keyword three ways: top performers, fresh uploads, and typical
# results. viewCount alone samples only mega-viral videos, which poisons
# every downstream average.
SEARCH_ORDERS = ("viewCount", "date", "relevance")

# a video only counts as Invincible content if it mentions one of these
ANCHOR_RE = re.compile(r"\b(invincible|omni.?man|viltrum\w*|grayson|thragg)\b")

# entities that describe a FORMAT rather than a topic (kept in reports,
# labeled so they don't masquerade as characters/arcs)
FORMAT_TOPICS = {"Comic lore", "Fan animation"}

# ---------------------------------------------------------------------------
# Invincible universe entity dictionary - used for hype detection.
# Matched against title + tags + description (word-boundary regex), but only
# for videos that pass the ANCHOR_RE gate above.
# ---------------------------------------------------------------------------
ENTITIES = {
    "Omni-Man / Nolan":        ["omni-man", "omni man", "omniman", "nolan grayson", "nolan"],
    "Mark Grayson":            ["mark grayson", "mark"],
    "Atom Eve":                ["atom eve", "eve"],
    "Thragg":                  ["thragg", "grand regent"],
    "Conquest":                ["conquest"],
    "Anissa":                  ["anissa"],
    "Battle Beast":            ["battle beast"],
    "Allen the Alien":         ["allen"],
    "Angstrom Levy":           ["angstrom", "angstrom levy"],
    "Cecil":                   ["cecil"],
    "Oliver / Kid Omni-Man":   ["oliver", "kid omni-man", "kid omni man"],
    "Robot / Rudy":            ["rudy", "robot"],
    "Rex Splode":              ["rex splode", "rex"],
    "The Immortal":            ["immortal"],
    "Debbie Grayson":          ["debbie"],
    "Amber":                   ["amber"],
    "Thula":                   ["thula"],
    "Space Racer":             ["space racer"],
    "Viltrumites / Viltrum":   ["viltrumite", "viltrumites", "viltrum"],
    "Viltrumite War (arc)":    ["viltrumite war"],
    "Invincible War (arc)":    ["invincible war"],
    "Guardians of the Globe":  ["guardians of the globe", "guardians"],
    "Season 4":                ["season 4", "s4"],
    "Season 3":                ["season 3", "s3"],
    "Comic lore":              ["comic", "comics", "issue", "lore"],
    "Fan animation":           ["fan animation", "fan-animation", "animated fight"],
}

# stopwords stripped when mining emergent topics from titles
STOPWORDS = {
    "the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "with", "is",
    "are", "was", "were", "be", "by", "at", "as", "it", "this", "that", "you",
    "your", "my", "i", "we", "he", "she", "they", "his", "her", "vs", "ft",
    "feat", "official", "full", "hd", "4k", "part", "ep", "episode", "video",
    "shorts", "short", "new", "how", "what", "why", "who", "from", "&", "-",
    "|", "no", "not", "all", "so", "but", "if", "up", "out", "&amp;", "gets",
    "get", "will", "when", "after", "before", "about", "into", "over", "just",
}


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_dt(s: str) -> datetime:
    return datetime.strptime(s[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)


def _parse_duration(iso_dur: str) -> int:
    """ISO-8601 PT#H#M#S -> total seconds."""
    m = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso_dur or "")
    if not m:
        return 0
    h, mi, s = (int(x) if x else 0 for x in m.groups())
    return h * 3600 + mi * 60 + s


def _fmt_dur(sec: int) -> str:
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h:d}:{m:02d}:{s:02d}" if h else f"{m:d}:{s:02d}"


class ChannelDiscovery:
    """Thin wrapper over the YouTube Data API v3 for niche intel."""

    def __init__(self, api_key: str = config.YOUTUBE_API_KEY):
        if not api_key:
            raise RuntimeError("YOUTUBE_API_KEY missing - set it in .env")
        self.yt = build("youtube", "v3", developerKey=api_key)

    # --- raw API helpers -------------------------------------------------
    def search_videos(self, keyword, max_results=50, days=180, order="viewCount"):
        """Search results (video ids + snippet) for a keyword within a window."""
        published_after = _iso(datetime.now(timezone.utc) - timedelta(days=days))
        params = dict(part="snippet", q=keyword, type="video", order=order,
                      publishedAfter=published_after)
        if config.INTEL_LANGUAGE:
            params["relevanceLanguage"] = config.INTEL_LANGUAGE
        if config.INTEL_REGION:
            params["regionCode"] = config.INTEL_REGION
        items, token, fetched = [], None, 0
        while fetched < max_results:
            resp = self.yt.search().list(
                maxResults=min(50, max_results - fetched),
                pageToken=token, **params,
            ).execute()
            batch = resp.get("items", [])
            items.extend(batch)
            fetched += len(batch)
            token = resp.get("nextPageToken")
            if not token or not batch:
                break
        return items

    def videos_details(self, video_ids):
        """Batch fetch full stats for any number of video ids (50 per call)."""
        out = []
        for i in range(0, len(video_ids), 50):
            chunk = video_ids[i:i + 50]
            resp = self.yt.videos().list(
                part="snippet,statistics,contentDetails",
                id=",".join(chunk),
            ).execute()
            out.extend(resp.get("items", []))
        return out

    def channels_details(self, channel_ids):
        out = {}
        ids = list(channel_ids)
        for i in range(0, len(ids), 50):
            chunk = ids[i:i + 50]
            resp = self.yt.channels().list(
                part="snippet,statistics,contentDetails",
                id=",".join(chunk),
            ).execute()
            for c in resp.get("items", []):
                out[c["id"]] = c
        return out

    def recent_uploads(self, uploads_playlist_id, max_days=95, max_items=200):
        """Channel's latest uploads: [(video_id, published_dt, title), ...].

        Paginates until uploads are older than max_days (so prolific Shorts
        channels aren't truncated at one page - the old 25-item cap made
        every busy channel report exactly 25 uploads/month).
        """
        cutoff = datetime.now(timezone.utc) - timedelta(days=max_days)
        out, token = [], None
        while len(out) < max_items:
            try:
                resp = self.yt.playlistItems().list(
                    part="snippet,contentDetails",
                    playlistId=uploads_playlist_id,
                    maxResults=50, pageToken=token,
                ).execute()
            except Exception as e:
                log.warning("playlist %s failed: %s", uploads_playlist_id, e)
                break
            batch = resp.get("items", [])
            oldest = None
            for it in batch:
                cd = it.get("contentDetails", {})
                vid, pub = cd.get("videoId"), cd.get("videoPublishedAt")
                title = it.get("snippet", {}).get("title", "")
                if vid and pub:
                    try:
                        dt = _parse_dt(pub)
                    except Exception:
                        continue
                    out.append((vid, dt, title))
                    oldest = dt if oldest is None or dt < oldest else oldest
            token = resp.get("nextPageToken")
            if not token or not batch or (oldest and oldest < cutoff):
                break
        return out


# ---------------------------------------------------------------------------
# metric helpers
# ---------------------------------------------------------------------------
def _engagement(stats):
    v = int(stats.get("viewCount", 0) or 0)
    likes = int(stats.get("likeCount", 0) or 0)
    comments = int(stats.get("commentCount", 0) or 0)
    rate = round((likes + comments) / v * 100, 2) if v else 0.0
    return v, likes, comments, rate


def _velocity_estimated(views: int, published: datetime, now: datetime) -> float:
    """Lifetime-average views/day. Floor age at 2 days so a 6-hour-old video
    doesn't post an absurd number."""
    age_days = max((now - published).total_seconds() / 86400, 2.0)
    return round(views / age_days, 1)


def _entity_patterns():
    """Compile word-boundary regexes once per entity."""
    compiled = {}
    for name, terms in ENTITIES.items():
        pats = [re.compile(r"\b" + re.escape(t).replace(r"\ ", r"\s+") + r"\b")
                for t in terms]
        compiled[name] = pats
    return compiled


def _match_entities(compiled, text):
    """Entity names found in text. Anchor-gated: generic terms like 'amber'
    or 'robot' only count when the text is verifiably Invincible content."""
    if not ANCHOR_RE.search(text):
        return []
    return [name for name, pats in compiled.items()
            if any(p.search(text) for p in pats)]


# ---------------------------------------------------------------------------
# snapshot persistence (true velocity between scans)
# ---------------------------------------------------------------------------
def _load_prev_snapshots(session, video_ids, before):
    """Latest snapshot per video id taken at/before `before` (naive UTC)."""
    best = {}
    ids = list(video_ids)
    for i in range(0, len(ids), 400):  # sqlite bound-variable limit
        rows = (session.query(VideoSnapshot)
                .filter(VideoSnapshot.video_id.in_(ids[i:i + 400]),
                        VideoSnapshot.scanned_at <= before).all())
        for s in rows:
            cur = best.get(s.video_id)
            if cur is None or s.scanned_at > cur.scanned_at:
                best[s.video_id] = s
    return best


def _save_snapshots(session, videos, now_naive):
    seen = set()
    for v in videos:
        vid = v["id"] if isinstance(v.get("id"), str) else None
        if not vid or vid in seen:
            continue
        seen.add(vid)
        st = v.get("statistics", {})
        session.add(VideoSnapshot(
            video_id=vid,
            views=int(st.get("viewCount", 0) or 0),
            likes=int(st.get("likeCount", 0) or 0),
            comments=int(st.get("commentCount", 0) or 0),
            scanned_at=now_naive,
        ))
    session.commit()


# ---------------------------------------------------------------------------
# main pipeline
# ---------------------------------------------------------------------------
def run_discover(argv=None):
    # --- parse CLI: keywords + optional --months N -----------------------
    argv = list(argv or [])
    months = config.INTEL_MONTHS
    if "--months" in argv:
        i = argv.index("--months")
        try:
            months = int(argv[i + 1])
            del argv[i:i + 2]
        except (IndexError, ValueError):
            print("Usage: python main.py discover [keywords...] [--months N]")
            return
    keywords = argv or config.NICHE_KEYWORDS
    window_days = months * 30
    now = datetime.now(timezone.utc)
    now_naive = now.replace(tzinfo=None)

    print(f"[INTEL] Niche keywords : {', '.join(keywords)}")
    print(f"[INTEL] Window         : last {months} months ({window_days} days)")
    if config.INTEL_LANGUAGE or config.INTEL_REGION:
        print(f"[INTEL] Locale bias    : lang={config.INTEL_LANGUAGE or '-'} "
              f"region={config.INTEL_REGION or '-'}")
    print()

    disc = ChannelDiscovery()
    session = get_session()

    # 1) gather candidate videos: 3 search orders per keyword --------------
    sources = defaultdict(set)   # video_id -> {orders it appeared under}
    for kw in keywords:
        counts = {}
        for order in SEARCH_ORDERS:
            try:
                found = disc.search_videos(kw, max_results=50,
                                           days=window_days, order=order)
                counts[order] = len(found)
                for v in found:
                    vid = v.get("id", {}).get("videoId")
                    if vid:
                        sources[vid].add(order)
            except Exception as e:
                log.warning("search '%s' (%s) failed: %s", kw, order, e)
        print(f"  '{kw}': " + ", ".join(f"{o}={n}" for o, n in counts.items()))
    video_ids = list(sources)
    if not video_ids:
        print("No videos found - check API key / quota / keywords.")
        session.close()
        return
    print(f"\n[INTEL] {len(video_ids)} unique videos. Fetching full stats...")

    # 2) full video details + previous snapshots for measured velocity -----
    videos = disc.videos_details(video_ids)
    prev = _load_prev_snapshots(session, video_ids,
                                now_naive - timedelta(hours=12))

    # 3) channel details for every channel that appeared -------------------
    channel_ids = {v["snippet"]["channelId"] for v in videos}
    print(f"[INTEL] {len(channel_ids)} unique channels. Fetching channel stats...")
    channels = disc.channels_details(channel_ids)

    # --- per-video rows + per-channel aggregation + hype mining ----------
    compiled = _entity_patterns()
    video_rows = []
    per_channel = defaultdict(list)          # cid -> [velocity, ...] (niche sample)
    entity_videos = defaultdict(list)        # entity -> [video_row, ...]
    bigram_counter = Counter()
    tag_counter = Counter()
    measured_count = 0

    for v in videos:
        sn, st = v["snippet"], v.get("statistics", {})
        cd = v.get("contentDetails", {})
        views, likes, comments, rate = _engagement(st)
        dur = _parse_duration(cd.get("duration", ""))
        published = _parse_dt(sn.get("publishedAt", "1970-01-01T00:00:00Z"))
        age_days = max(int((now - published).days), 0)
        vid_id = v["id"]

        # velocity: measured between scans when possible, else lifetime avg
        snap = prev.get(vid_id)
        vel, vtype = None, "estimated"
        if snap is not None:
            dt_days = (now_naive - snap.scanned_at).total_seconds() / 86400
            if dt_days >= 0.5:
                vel = round(max(views - snap.views, 0) / dt_days, 1)
                vtype = "measured"
                measured_count += 1
        if vel is None:
            vel = _velocity_estimated(views, published, now)

        cid = sn["channelId"]
        tags = sn.get("tags", []) or []
        blob = " ".join([sn.get("title", ""), " ".join(tags),
                         sn.get("description", "")[:500]]).lower()
        topics = _match_entities(compiled, blob)

        row = {
            "title": sn.get("title", ""),
            "channel": sn.get("channelTitle", ""),
            "video_url": f"https://youtu.be/{vid_id}",
            "views": views,
            "views_per_day": vel,
            "velocity_type": vtype,
            "found_via": ";".join(sorted(sources.get(vid_id, []))),
            "likes": likes,
            "comments": comments,
            "engagement_%": rate,
            "duration": _fmt_dur(dur),
            "duration_sec": dur,
            "is_short": "yes" if dur and dur <= 60 else "no",
            "published": sn.get("publishedAt", "")[:10],
            "age_days": age_days,
            "topics": "; ".join(topics),
            "tag_count": len(tags),
            "tags": "; ".join(tags[:12]),
            "thumbnail_url": (sn.get("thumbnails", {}).get("high", {})
                              or sn.get("thumbnails", {}).get("default", {})).get("url", ""),
            "channel_url": f"https://www.youtube.com/channel/{cid}",
        }
        video_rows.append(row)
        per_channel[cid].append(vel)
        for name in topics:
            entity_videos[name].append(row)

        # emergent topics: bigrams from titles (only for anchored videos so
        # off-topic search noise doesn't pollute the trend list)
        if topics or ANCHOR_RE.search(blob):
            words = [w for w in re.findall(r"[a-z0-9']+", sn.get("title", "").lower())
                     if len(w) > 2 and w not in STOPWORDS]
            for a, b in zip(words, words[1:]):
                bigram_counter[f"{a} {b}"] += 1
            for tag in tags:
                tag_counter[tag.lower()] += 1

    video_rows.sort(key=lambda r: r["views"], reverse=True)
    print(f"[INTEL] Velocity: {measured_count} measured (seen in a previous "
          f"scan), {len(video_rows) - measured_count} estimated (first scan)")

    # --- channels: uploads, niche relevance, velocity ---------------------
    def _is_niche_title(title):
        t = title.lower()
        return bool(ANCHOR_RE.search(t)) or bool(_match_entities(compiled, t))

    basic = []
    for cid, cdata in channels.items():
        st = cdata.get("statistics", {})
        sn = cdata.get("snippet", {})
        uploads_pl = (cdata.get("contentDetails", {})
                      .get("relatedPlaylists", {}).get("uploads"))
        sample = per_channel.get(cid, [])
        basic.append({
            "cid": cid, "sn": sn, "st": st, "uploads_pl": uploads_pl,
            "sample_velocity": statistics.median(sample) if sample else 0,
            "sample_count": len(sample),
        })

    print(f"[INTEL] Scanning recent uploads of {len(basic)} channels "
          f"(paginated to 90 days)...")
    for b in basic:
        b["uploads"] = (disc.recent_uploads(b["uploads_pl"])
                        if b["uploads_pl"] else [])
        titles = [t for _, _, t in b["uploads"]]
        b["niche_share"] = (sum(_is_niche_title(t) for t in titles) / len(titles)
                            if titles else 0.0)

    # deep-scan selection: niche-relevant AND fast channels first, so a
    # cooking channel with one viral Invincible short doesn't steal a slot
    basic.sort(key=lambda b: b["sample_velocity"] * (0.2 + 0.8 * b["niche_share"]),
               reverse=True)
    deep_set = {b["cid"] for b in basic[:config.INTEL_DEEP_SCAN_CHANNELS]}

    print(f"[INTEL] Deep-scanning velocity for top {len(deep_set)} channels...")
    deep_videos_all = []
    channel_rows = []
    for b in basic:
        cid, sn, st = b["cid"], b["sn"], b["st"]
        uploads = b["uploads"]
        dates = [d for _, d, _ in uploads]
        last_upload = max(dates).strftime("%Y-%m-%d") if dates else ""
        up30 = sum(1 for d in dates if (now - d).days <= 30)
        up90 = sum(1 for d in dates if (now - d).days <= 90)

        recent_vel, deep_scanned = 0.0, False
        if cid in deep_set and uploads:
            recent_ids = [vid for vid, d, _ in uploads
                          if (now - d).days <= window_days][:25]
            details = disc.videos_details(recent_ids) if recent_ids else []
            deep_videos_all.extend(details)
            vels = []
            for dv in details:
                dviews = int(dv.get("statistics", {}).get("viewCount", 0) or 0)
                pub = _parse_dt(dv["snippet"].get("publishedAt", "1970-01-01T00:00:00Z"))
                vels.append(_velocity_estimated(dviews, pub, now))
            if vels:
                recent_vel = round(statistics.median(vels), 1)
                deep_scanned = True

        velocity = recent_vel if deep_scanned else round(b["sample_velocity"], 1)
        # composite: velocity x activity (log-damped) x niche relevance
        score = round(velocity * math.log1p(up90 + 1)
                      * (0.2 + 0.8 * b["niche_share"]), 1)

        subs_hidden = bool(st.get("hiddenSubscriberCount"))
        subs = "" if subs_hidden else int(st.get("subscriberCount", 0) or 0)
        total_views = int(st.get("viewCount", 0) or 0)
        vid_count = int(st.get("videoCount", 0) or 0)
        channel_rows.append({
            "channel": sn.get("title", ""),
            "channel_url": f"https://www.youtube.com/channel/{cid}",
            "channel_score": score,
            "niche_share_%": round(b["niche_share"] * 100),
            "views_per_day_median": velocity,
            "deep_scanned": "yes" if deep_scanned else "no",
            "uploads_last_30d": up30,
            "uploads_per_week": round(up90 / (90 / 7), 1),
            "last_upload": last_upload,
            "videos_in_sample": b["sample_count"],
            "subscribers": subs,
            "total_views": total_views,
            "total_videos": vid_count,
            "avg_views_per_video": round(total_views / vid_count) if vid_count else 0,
            "country": sn.get("country", ""),
        })
    channel_rows.sort(key=lambda r: r["channel_score"], reverse=True)

    # --- entity hype table -------------------------------------------------
    # Freshness is judged RELATIVE to the whole sample: with date-order
    # sampling the sample is inherently fresh-heavy, so an absolute
    # threshold would flag everything. A topic is only hot if its fresh
    # velocity share clearly exceeds the sample baseline.
    overall_med_vel = statistics.median([r["views_per_day"] for r in video_rows]) or 1
    all_vel = sum(r["views_per_day"] for r in video_rows) or 1
    baseline_fresh = (sum(r["views_per_day"] for r in video_rows
                          if r["age_days"] <= 30) / all_vel) or 0.01
    hype_rows = []
    for name, rows in entity_videos.items():
        vels = [r["views_per_day"] for r in rows]
        ages = [r["age_days"] for r in rows]
        total_vel = sum(vels) or 1
        med_age = statistics.median(ages)
        newest = min(ages)
        fresh = [(v, a) for v, a in zip(vels, ages) if a <= 30]
        fresh_share = sum(v for v, _ in fresh) / total_vel
        rel_fresh = fresh_share / baseline_fresh
        hype = sum(v * (1.5 if a <= 30 else 1.0 if a <= 60 else 0.7)
                   for v, a in zip(vels, ages))
        # status: MICRO-HYPE needs a real sample (small topics are noise)
        enough = len(rows) >= config.INTEL_MIN_TOPIC_VIDEOS
        if (enough and len(fresh) >= 3 and rel_fresh >= 1.25
                and statistics.median(vels) >= overall_med_vel):
            status = "MICRO-HYPE (hot right now)"
        elif len(fresh) >= 2 and rel_fresh >= 1.05:
            status = "HEATING UP (fresh momentum)"
        elif newest > 60:
            status = "COOLING (nothing fresh)"
        else:
            status = "STEADY (evergreen)"
        confidence = ("high" if len(rows) >= 15
                      else "medium" if len(rows) >= config.INTEL_MIN_TOPIC_VIDEOS
                      else "low")
        hype_rows.append({
            "topic": name,
            "kind": "format" if name in FORMAT_TOPICS else "topic",
            "status": status,
            "confidence": confidence,
            "hype_score": round(hype),
            "videos": len(rows),
            "fresh_videos_30d": len(fresh),
            "fresh_velocity_share_%": round(fresh_share * 100),
            "fresh_vs_baseline": round(rel_fresh, 2),
            "total_views": sum(r["views"] for r in rows),
            "total_views_per_day": round(total_vel),
            "median_video_age_days": int(med_age),
            "newest_video_age_days": newest,
            "avg_engagement_%": round(statistics.mean(r["engagement_%"] for r in rows), 2),
            "top_video": max(rows, key=lambda r: r["views_per_day"])["title"][:70],
        })
    hype_rows.sort(key=lambda r: r["hype_score"], reverse=True)

    emergent_rows = ([{"type": "title_bigram", "term": t, "count": c}
                      for t, c in bigram_counter.most_common(40) if c >= 3]
                     + [{"type": "video_tag", "term": t, "count": c}
                        for t, c in tag_counter.most_common(40)])

    # --- growth strategy insights (tips & tricks) -------------------------
    insights_md = generate_insights(video_rows, hype_rows, channel_rows,
                                    months=months, now=now)

    # --- persist snapshots so the NEXT scan gets measured velocity --------
    _save_snapshots(session, videos + deep_videos_all, now_naive)
    session.close()

    # --- write reports -----------------------------------------------------
    stamp = now.strftime("%Y%m%d_%H%M")
    ch_path = RESEARCH_DIR / f"channels_{stamp}.csv"
    vid_path = RESEARCH_DIR / f"videos_{stamp}.csv"
    hype_path = RESEARCH_DIR / f"hype_topics_{stamp}.csv"
    topics_path = RESEARCH_DIR / f"topics_{stamp}.csv"
    tips_path = RESEARCH_DIR / f"insights_{stamp}.md"

    _write_csv(ch_path, channel_rows)
    _write_csv(vid_path, video_rows)
    _write_csv(hype_path, hype_rows)
    _write_csv(topics_path, emergent_rows)
    tips_path.write_text(insights_md, encoding="utf-8")

    # --- console summary ---------------------------------------------------
    print("\n" + "=" * 78)
    print("TOP COMPETITOR CHANNELS (velocity x activity x niche relevance)")
    print("=" * 78)
    for r in channel_rows[:15]:
        print(f"  {r['channel'][:28]:28} | score {r['channel_score']:>9,.0f} | "
              f"vel {r['views_per_day_median']:>8,.0f}/day | "
              f"niche {r['niche_share_%']:>3}% | {r['uploads_per_week']:>4} up/wk")
        print(f"      {r['channel_url']}")

    print("\n" + "=" * 78)
    print("TOP VIDEOS (by total views)")
    print("=" * 78)
    for r in video_rows[:12]:
        mark = "Δ" if r["velocity_type"] == "measured" else "~"
        print(f"  {r['views']:>10,} views | {mark}{r['views_per_day']:>8,.0f}/day | "
              f"{r['engagement_%']:>5}% eng | {r['duration']:>7} | {r['title'][:40]}")
        print(f"      {r['video_url']}  ({r['channel']})")

    fastest = sorted(video_rows, key=lambda r: r["views_per_day"], reverse=True)[:10]
    print("\n" + "=" * 78)
    print("FASTEST-RISING VIDEOS (views/day; Δ = measured between scans)")
    print("=" * 78)
    for r in fastest:
        mark = "Δ" if r["velocity_type"] == "measured" else "~"
        print(f"  {mark}{r['views_per_day']:>9,.0f}/day | {r['age_days']:>3}d old | "
              f"{r['views']:>10,} views | {r['title'][:42]}")

    print("\n" + "=" * 78)
    print("TOPIC HYPE RADAR (Invincible universe)")
    print("=" * 78)
    for r in hype_rows[:18]:
        print(f"  {r['topic'][:26]:26} | {r['status']:26} | conf {r['confidence']:6} | "
              f"{r['videos']:>3} vids | {r['total_views_per_day']:>9,}/day")

    print("\n" + "=" * 78)
    print("Reports saved:")
    print(f"  Channels     : {ch_path}")
    print(f"  Videos       : {vid_path}")
    print(f"  Hype topics  : {hype_path}")
    print(f"  Emergent     : {topics_path}")
    print(f"  Growth tips  : {tips_path}")
    print("=" * 78)


def _write_csv(path, rows):
    if not rows:
        return
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

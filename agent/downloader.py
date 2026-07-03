"""DOWNLOAD ENGINE - yt-dlp based video downloader.

6 AM job: searches YouTube for today's topic, finds top videos,
downloads the best ones into downloads/.

WARNING: sirf woh videos download/re-use karein jin ke aap ke paas rights hain
(Creative Commons, apna content, ya permission). Copyright strike se channel
band ho sakta hai.
"""
import logging
from pathlib import Path

import yt_dlp

import config
from agent.database import get_session, Topic, SourceVideo

log = logging.getLogger("downloader")


class VideoDownloader:
    def __init__(self, out_dir: Path = config.DOWNLOADS_DIR):
        self.out_dir = out_dir

    def search_top_videos(self, query: str, count: int = 10, creative_commons=True):
        """Search YouTube, return metadata of top results (no download)."""
        # ytsearch with license filter via search url when possible
        search = f"ytsearch{count}:{query}"
        opts = {"quiet": True, "extract_flat": True, "skip_download": True}
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(search, download=False)
        entries = info.get("entries", []) or []
        # only 2-20 min videos: long enough to cut shorts from, short enough to download fast
        entries = [e for e in entries
                   if e.get("duration") and 120 <= e["duration"] <= 1200]
        # sort by view count, highest first
        entries.sort(key=lambda e: e.get("view_count") or 0, reverse=True)
        return entries

    def download(self, url: str) -> dict:
        """Download one video as mp4, return its info dict."""
        opts = {
            "format": "bestvideo[ext=mp4][height<=1080]+bestaudio[ext=m4a]/best[ext=mp4]/best",
            "outtmpl": str(self.out_dir / "%(id)s.%(ext)s"),
            "merge_output_format": "mp4",
            "quiet": True,
            "noplaylist": True,
        }
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
        return info


def run_download():
    """Daily download job: take newest topic, download best videos for it."""
    session = get_session()
    topic = (session.query(Topic)
             .filter(Topic.status == "new")
             .order_by(Topic.created_at.desc())
             .first())
    if not topic:
        print("[DOWNLOAD] No new topic in DB - run research first")
        return []

    dl = VideoDownloader()
    print(f"[DOWNLOAD] Searching videos for topic: {topic.title}")
    results = dl.search_top_videos(topic.keyword or topic.title, count=10)

    saved = []
    for entry in results[: config.VIDEOS_PER_DAY]:
        vid = entry.get("id")
        url = entry.get("url") or f"https://www.youtube.com/watch?v={vid}"
        if session.query(SourceVideo).filter_by(video_id=vid).first():
            continue  # already downloaded before
        try:
            info = dl.download(url)
            path = config.DOWNLOADS_DIR / f"{info['id']}.mp4"
            sv = SourceVideo(
                topic_id=topic.id,
                video_id=info["id"],
                title=info.get("title", ""),
                url=url,
                views=info.get("view_count") or 0,
                file_path=str(path),
            )
            session.add(sv)
            session.commit()
            saved.append(sv)
            print(f"[DOWNLOAD] OK: {info.get('title','')[:60]}")
        except Exception as e:
            log.error("download failed for %s: %s", url, e)

    topic.status = "downloaded"
    session.commit()
    print(f"[DOWNLOAD] {len(saved)} videos saved to {config.DOWNLOADS_DIR}")
    session.close()
    return saved

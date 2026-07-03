"""RESEARCH ENGINE - finds trending topics via YouTube Data API v3.

5 AM job: checks trending videos + searches niche keywords,
scores them by views, stores the best topics in the database.
"""
import logging

from googleapiclient.discovery import build

import config
from agent.database import get_session, Topic

log = logging.getLogger("research")


class TrendAnalyzer:
    def __init__(self, api_key: str = config.YOUTUBE_API_KEY):
        if not api_key:
            raise RuntimeError("YOUTUBE_API_KEY missing - set it in .env")
        self.youtube = build("youtube", "v3", developerKey=api_key)

    def get_trending_videos(self, region="US", max_results=25):
        """Official trending chart (guide's 'trendingVideos' is actually 'mostPopular')."""
        request = self.youtube.videos().list(
            part="snippet,statistics",
            chart="mostPopular",
            regionCode=region,
            maxResults=max_results,
        )
        return request.execute().get("items", [])

    def search_keyword(self, keyword: str, max_results=10):
        """Top viewed recent videos for a niche keyword."""
        request = self.youtube.search().list(
            part="snippet",
            q=keyword,
            type="video",
            order="viewCount",
            publishedAfter=self._week_ago(),
            maxResults=max_results,
        )
        items = request.execute().get("items", [])
        ids = [i["id"]["videoId"] for i in items]
        if not ids:
            return []
        stats = self.youtube.videos().list(
            part="snippet,statistics", id=",".join(ids)
        ).execute().get("items", [])
        return stats

    @staticmethod
    def _week_ago():
        from datetime import datetime, timedelta
        return (datetime.utcnow() - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")


def run_research():
    """Daily research job: generate topic ideas, pick the best, store in DB."""
    analyzer = TrendAnalyzer()
    session = get_session()
    ideas = []

    for kw in config.NICHE_KEYWORDS:
        try:
            for v in analyzer.search_keyword(kw, max_results=5):
                views = int(v.get("statistics", {}).get("viewCount", 0))
                ideas.append((kw, v["snippet"]["title"], views))
        except Exception as e:
            log.warning("keyword '%s' failed: %s", kw, e)

    if not ideas:
        log.error("No ideas found - check API key / quota")
        return None

    # pick top 5 by views, save the best one as today's topic
    ideas.sort(key=lambda x: x[2], reverse=True)
    best = ideas[0]
    topic = Topic(title=best[1], keyword=best[0], score=best[2])
    session.add(topic)
    session.commit()
    log.info("Today's topic: %s (keyword=%s, %s views)", best[1], best[0], best[2])
    print(f"[RESEARCH] Topic chosen: {best[1]}  ({best[2]:,} views, keyword: {best[0]})")
    session.close()
    return topic

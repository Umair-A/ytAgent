"""Central configuration - loads .env and defines all paths."""
import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).parent
load_dotenv(BASE_DIR / ".env")

# --- Directories ---
DOWNLOADS_DIR = BASE_DIR / "downloads"
OUTPUT_DIR = BASE_DIR / "output"
THUMBS_DIR = BASE_DIR / "thumbnails"
MUSIC_DIR = BASE_DIR / "music"          # drop royalty-free mp3s here
DB_PATH = BASE_DIR / "agent.db"

for d in (DOWNLOADS_DIR, OUTPUT_DIR, THUMBS_DIR, MUSIC_DIR):
    d.mkdir(exist_ok=True)

# --- API Keys ---
YOUTUBE_API_KEY = os.getenv("YOUTUBE_API_KEY", "")

# --- Behaviour ---
NICHE_KEYWORDS = [k.strip() for k in os.getenv("NICHE_KEYWORDS", "motivation").split(",") if k.strip()]

# --- Competitive intel (discover command) ---
INTEL_MONTHS = int(os.getenv("INTEL_MONTHS", "6"))                       # scan window
INTEL_DEEP_SCAN_CHANNELS = int(os.getenv("INTEL_DEEP_SCAN_CHANNELS", "25"))  # channels to deep-scan for velocity
INTEL_LANGUAGE = os.getenv("INTEL_LANGUAGE", "").strip()   # e.g. "en" - filters search results
INTEL_REGION = os.getenv("INTEL_REGION", "").strip()       # e.g. "US"
INTEL_MIN_TOPIC_VIDEOS = int(os.getenv("INTEL_MIN_TOPIC_VIDEOS", "5"))  # min sample for MICRO-HYPE
VIDEOS_PER_DAY = int(os.getenv("VIDEOS_PER_DAY", "3"))
SHORTS_30S_COUNT = int(os.getenv("SHORTS_30S_COUNT", "10"))
SHORTS_60S_COUNT = int(os.getenv("SHORTS_60S_COUNT", "5"))
UPLOAD_PRIVACY = os.getenv("UPLOAD_PRIVACY", "unlisted")

# --- Schedule (24h clock) ---
RESEARCH_HOUR = 5
DOWNLOAD_HOUR = 6
EDIT_HOUR = 14
UPLOAD_HOUR = 18
MONITOR_HOUR = 9

# OAuth files for YouTube upload
CLIENT_SECRETS_FILE = BASE_DIR / "client_secrets.json"
TOKEN_FILE = BASE_DIR / "token.json"

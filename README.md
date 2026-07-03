# 🤖 YouTube Auto Agent — AI Viral Shorts Automation

An end-to-end, fully automated YouTube Shorts pipeline. It researches trending topics, downloads source videos, edits them into vertical 9:16 shorts (blurred background, captions, background music, auto thumbnails), uploads them to your YouTube channel on a schedule, and tracks their performance — all hands-free.

**Pipeline:** `Research → Download → Edit → Upload → Monitor`

[![Python](https://img.shields.io/badge/Python-3.10%2B-blue?logo=python&logoColor=white)](https://www.python.org/)
[![FFmpeg](https://img.shields.io/badge/FFmpeg-required-green?logo=ffmpeg)](https://ffmpeg.org/)
[![YouTube API](https://img.shields.io/badge/YouTube%20Data%20API-v3-red?logo=youtube)](https://developers.google.com/youtube/v3)
[![License](https://img.shields.io/badge/License-MIT-yellow.svg)](#-license)

---

## 📑 Table of Contents

- [Features](#-features)
- [How It Works](#-how-it-works)
- [Project Structure](#-project-structure)
- [Requirements](#-requirements)
- [Installation](#-installation)
- [Configuration](#%EF%B8%8F-configuration)
- [YouTube API Setup](#-youtube-api-setup)
- [Usage](#%EF%B8%8F-usage)
- [Dashboard](#-dashboard)
- [Optional Extras](#-optional-extras)
- [Troubleshooting](#-troubleshooting)
- [Important Notes & Disclaimer](#%EF%B8%8F-important-notes--disclaimer)
- [Developer](#-developer)
- [License](#-license)

---

## ✨ Features

- 🔍 **Trend Research** — finds trending topics in your niche daily via the YouTube Data API (optional Reddit trends via PRAW)
- ⬇️ **Smart Downloader** — grabs top-performing source videos with `yt-dlp`
- ✂️ **Auto Editor** — cuts videos into 30s and 60s vertical (9:16) shorts using FFmpeg:
  - Blurred background fill for non-vertical footage
  - Burned-in captions
  - Royalty-free background music (just drop MP3s in `music/`)
  - Auto-generated thumbnails
- 🗣️ **AI Captions (optional)** — accurate speech-to-text captions with OpenAI Whisper
- ⬆️ **Auto Uploader** — uploads to your channel via the YouTube API with title, description, tags, and privacy control
- 📊 **Stats Monitor** — tracks views, likes, and comments of every uploaded short
- ⏰ **24/7 Scheduler** — each job runs automatically at its scheduled time (APScheduler)
- 🖥️ **Web Dashboard** — Flask dashboard with pipeline stats at `http://127.0.0.1:5000`
- 💾 **SQLite Database** — topics, videos, shorts, and stats are all persisted in `agent.db`

---

## 🔄 How It Works

The agent runs five scheduled jobs every day:

| Time  | Job        | What it does |
|-------|------------|--------------|
| 05:00 | `research` | Searches trending topics in your niche via the YouTube API and saves the best one to the database |
| 06:00 | `download` | Downloads the top videos for that topic with yt-dlp |
| 14:00 | `edit`     | Cuts each video into 30s/60s vertical shorts (blur background, captions, music, thumbnail) |
| 18:00 | `upload`   | Uploads finished shorts to your YouTube channel |
| 09:00 | `monitor`  | Pulls views/likes/comments for previously uploaded shorts |

> Job times are defined in `config.py` (`RESEARCH_HOUR`, `DOWNLOAD_HOUR`, `EDIT_HOUR`, `UPLOAD_HOUR`, `MONITOR_HOUR`) and can be changed easily.

---

## 📂 Project Structure

```
youtube-auto-agent/
├── main.py               # Entry point + 24/7 scheduler
├── config.py             # Central settings (loads .env)
├── run.bat               # Windows launcher (activates venv + runs main.py)
├── requirements.txt      # Python dependencies
├── .env.example          # Template for your environment variables
├── client_secrets.json   # OAuth credentials for upload (you provide this)
├── agent.db              # SQLite database (auto-created)
│
├── agent/
│   ├── research.py       # Trending topic finder (YouTube Data API)
│   ├── downloader.py     # yt-dlp video downloader
│   ├── editor.py         # FFmpeg shorts cutter (9:16 + blur bg + music)
│   ├── captions.py       # Whisper AI captions (optional)
│   ├── uploader.py       # YouTube upload + stats monitor
│   ├── dashboard.py      # Flask web dashboard
│   └── database.py       # SQLite models (topics, videos, shorts, stats)
│
├── downloads/            # Downloaded source videos
├── output/               # Finished shorts, ready to upload
├── thumbnails/           # Auto-generated thumbnails
└── music/                # Drop royalty-free .mp3 files here
```

---

## 🧰 Requirements

- **Python 3.10+** (developed on 3.13)
- **FFmpeg** installed and available in `PATH` — [download here](https://ffmpeg.org/download.html)
- A **Google Cloud** account (free) for the YouTube Data API
- Windows, macOS, or Linux (the included `run.bat` is Windows-only; on macOS/Linux use `python main.py <command>` directly)

---

## 🚀 Installation

```bash
# 1. Clone the repository
git clone https://github.com/imabbas8/youtube-auto-agent.git
cd youtube-auto-agent

# 2. Create a virtual environment
python -m venv venv

# 3. Activate it
#    Windows:
venv\Scripts\activate
#    macOS / Linux:
source venv/bin/activate

# 4. Install dependencies
pip install -r requirements.txt

# 5. Create your .env from the template
#    Windows:
copy .env.example .env
#    macOS / Linux:
cp .env.example .env
```

---

## ⚙️ Configuration

Open `.env` and fill in your values:

| Variable | Description | Default |
|----------|-------------|---------|
| `YOUTUBE_API_KEY` | YouTube Data API v3 key (see [setup below](#-youtube-api-setup)) | — (required) |
| `NICHE_KEYWORDS` | Your niche keywords, comma separated — the agent picks trending topics from these | `motivation` |
| `VIDEOS_PER_DAY` | Number of source videos to download per day | `3` |
| `SHORTS_30S_COUNT` | How many 30-second shorts to cut | `10` |
| `SHORTS_60S_COUNT` | How many 60-second shorts to cut | `5` |
| `UPLOAD_PRIVACY` | Upload privacy: `public`, `unlisted`, or `private` | `unlisted` |
| `REDDIT_CLIENT_ID` | Optional — Reddit API for extra trend research | empty |
| `REDDIT_CLIENT_SECRET` | Optional — Reddit API secret | empty |

Example:

```env
YOUTUBE_API_KEY=AIzaSy...your_key_here
NICHE_KEYWORDS=motivation,tech gadgets,funny animals
VIDEOS_PER_DAY=3
SHORTS_30S_COUNT=10
SHORTS_60S_COUNT=5
UPLOAD_PRIVACY=unlisted
```

---

## 🔑 YouTube API Setup

### Step 1 — API Key (for research & monitoring)

1. Go to the [Google Cloud Console](https://console.cloud.google.com)
2. Create a **New Project**
3. Go to **APIs & Services → Library** → enable **YouTube Data API v3**
4. Go to **Credentials → Create Credentials → API Key**
5. Copy the key into `YOUTUBE_API_KEY` in your `.env`

### Step 2 — OAuth Client (for uploading)

1. In the same project, open **OAuth consent screen** → choose **External** → add your Gmail as a **test user**
2. Go to **Credentials → Create Credentials → OAuth client ID** → choose **Desktop app**
3. Download the JSON file and save it in the project root as **`client_secrets.json`**
4. The first time you run an upload, a browser window opens — log in with the Google account that owns your YouTube channel
5. A `token.json` is saved automatically; future uploads won't ask again

> ⚠️ Never commit `client_secrets.json`, `token.json`, or `.env` to Git — they are already listed in `.gitignore`.

---

## ▶️ Usage

**Windows (with `run.bat`):**

```bat
run.bat run-once     :: Run the full pipeline right now (best for testing)
run.bat start        :: Start the 24/7 scheduler (jobs run at their set times)
run.bat dashboard    :: Launch the web dashboard at http://127.0.0.1:5000
```

Or run individual steps:

```bat
run.bat research     :: Find today's trending topic
run.bat download     :: Download top videos for the topic
run.bat edit         :: Cut videos into shorts
run.bat upload       :: Upload shorts to YouTube
run.bat monitor      :: Pull view/like/comment stats
```

**macOS / Linux (or any activated venv):**

```bash
python main.py run-once
python main.py start
python main.py dashboard
# ...same sub-commands as above
```

**Recommended first run:** `run.bat run-once` — it walks through the whole pipeline once so you can verify every stage works before leaving the scheduler running 24/7.

---

## 📊 Dashboard

```bat
run.bat dashboard
```

Then open **http://127.0.0.1:5000** in your browser to see:

- Today's researched topic
- Downloaded videos and generated shorts
- Upload status of each short
- Views / likes / comments per short

---

## 🎁 Optional Extras

**Background music** — drop any royalty-free `.mp3` files into the `music/` folder; the editor automatically mixes them into your shorts.

**AI captions (Whisper)** — for accurate speech-to-text captions:

```bash
pip install openai-whisper
```

> Note: this pulls in PyTorch (~3 GB download). Without it, the pipeline still works — it just skips AI captions.

**Reddit trend research** — create an app at [reddit.com/prefs/apps](https://www.reddit.com/prefs/apps) and add `REDDIT_CLIENT_ID` / `REDDIT_CLIENT_SECRET` to `.env` for extra trend signals.

---

## 🛠 Troubleshooting

| Problem | Fix |
|---------|-----|
| `ffmpeg not found` | Install FFmpeg and add it to your system `PATH`, then restart the terminal |
| `HttpError 403: quotaExceeded` | The YouTube API free quota is 10,000 units/day — each upload costs ~1,600. Reduce daily uploads or wait for the quota reset (midnight PT) |
| Download fails / `yt-dlp` errors | YouTube changes frequently — update with `pip install -U yt-dlp` |
| OAuth browser window doesn't open | Delete `token.json` and run `run.bat upload` again |
| `access_denied` during OAuth | Add your Gmail as a **test user** on the OAuth consent screen |
| Emoji/Unicode crash in console | Already handled — `main.py` forces UTF-8 output on Windows |
| Shorts have no captions | Whisper is optional; install it with `pip install openai-whisper` |

---

## ⚠️ Important Notes & Disclaimer

This tool is designed for **your own content and channels**. Two things are deliberately **not** included, because they violate platform rules and get accounts banned:

1. **No auto account/channel creation** — Google has no API for creating Gmail accounts, and mass-creating accounts with browser automation violates Google/TikTok/Instagram Terms of Service. This bot works with **your own real channel(s)**.
2. **Re-uploading other people's videos is your responsibility** — re-uploading copyrighted content is a guaranteed copyright strike (3 strikes = channel deleted, and monetization is denied forever). Use the pipeline with:
   - Your own recorded or AI-generated content, or
   - Creative Commons / explicitly permitted videos.

   The downloader works; **what** you download and upload is on you.

3. **TikTok/Instagram auto-upload** is not included — their official APIs are only available to approved business apps. Start with YouTube; other platforms can be added later.

> **Disclaimer:** This project is for educational and personal-automation purposes. The developer is not responsible for misuse, Terms of Service violations, or copyright infringement committed with this tool.

---

## 👨‍💻 Developer

**Abbas Aslam**

- 📧 Email: [imabbasaslam8@gmail.com](mailto:imabbasaslam8@gmail.com)
- 🐙 GitHub: [@imabbas8](https://github.com/imabbas8)
- 📦 Repository: [github.com/imabbas8/youtube-auto-agent](https://github.com/imabbas8/youtube-auto-agent)

Found a bug or have a feature idea? [Open an issue](https://github.com/imabbas8/youtube-auto-agent/issues) or submit a pull request — contributions are welcome!

---

## 📄 License

This project is licensed under the **MIT License** — you are free to use, modify, and distribute it with attribution.

---

<p align="center">Made with ❤️ by <a href="https://github.com/imabbas8">Abbas Aslam</a> — if this project helps you, give it a ⭐ on GitHub!</p>

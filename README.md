# 🤖 AI Viral Video Agent

PDF guide (`AI_VIDEO_AGENT_COMPLETE_GUIDE.pdf`) ke mutabiq bana hua fully-automated
shorts pipeline: **Research → Download → Edit → Upload → Monitor**.

## Pipeline (guide wala flow)

| Time  | Job      | Kya karta hai |
|-------|----------|---------------|
| 05:00 | research | YouTube API se trending topics dhoondta hai, best topic DB mein save |
| 06:00 | download | Topic ke top videos yt-dlp se download karta hai |
| 14:00 | edit     | Har video ko 30s/60s vertical shorts mein kaat'ta hai (blur bg, captions, music, thumbnail) |
| 18:00 | upload   | YouTube API se aap ke channel par upload |
| 09:00 | monitor  | Views/likes/comments track karta hai |

## Setup (one time)

```bat
cd "C:\Users\Debug Flow\Documents\pk\youtbe_automation"
venv\Scripts\pip install -r requirements.txt
copy .env.example .env
```

Phir `.env` kholain aur bharain:

1. **YOUTUBE_API_KEY** — [Google Cloud Console](https://console.cloud.google.com) →
   New Project → "YouTube Data API v3" enable → Credentials → API Key
2. **NICHE_KEYWORDS** — apne niche ke keywords (comma separated)

**Upload ke liye (OAuth):**
1. Wohi Google Cloud project → OAuth consent screen → External → apna Gmail test user add karein
2. Credentials → Create OAuth client ID → **Desktop app** → JSON download
3. File ko `client_secrets.json` naam se project folder mein rakhein
4. Pehli baar `run.bat upload` par browser khulega → channel wale account se login

**Optional:**
- `music\` folder mein royalty-free `.mp3` daalein → auto background music
- AI captions chahiye to: `venv\Scripts\pip install openai-whisper` (~3GB, torch)

## Chalana

```bat
run.bat run-once     :: poora pipeline abhi chalao (test ke liye best)
run.bat start        :: 24/7 scheduler (guide wale times par auto chalega)
run.bat dashboard    :: http://127.0.0.1:5000 par stats dashboard
```

Ya alag-alag steps: `run.bat research`, `run.bat download`, `run.bat edit`, `run.bat upload`, `run.bat monitor`

## ⚠️ Zaroori baatein (guide se farq)

PDF guide ke 2 hisse **jaan boojh kar nahi banaye** kyunki wo kaam nahi karte / account band karwa dete hain:

1. **Auto Gmail/channel creation (Part 3)** — Google ka koi API Gmail accounts
   banane ke liye exist hi nahi karta. Selenium se mass accounts banana Google/TikTok/
   Instagram ki ToS violation hai — accounts turant ban hote hain aur ye fraud count
   hota hai. Ye bot **aap ke apne asli channel(s)** par chalta hai.
2. **Doosron ke videos re-upload** — copyright strike ka pakka nuskha hai (3 strikes =
   channel delete, monetization kabhi nahi milegi). Isliye:
   - Apne recorded/AI-generated content par pipeline chalayein, ya
   - Creative Commons / permission wale videos use karein.
   Downloader kaam karta hai, lekin kya download karna hai wo aap ki zimmedari hai.

3. TikTok/Instagram auto-upload guide mein likha hai lekin unke official APIs sirf
   approved business apps ko milte hain — pehle YouTube se start karein, baad mein
   add kar sakte hain.

## Structure

```
main.py              entry point + scheduler
config.py            settings (.env se load)
agent/research.py    trending topic finder (YouTube Data API)
agent/downloader.py  yt-dlp downloader
agent/editor.py      ffmpeg shorts cutter (vertical 9:16 + blur bg)
agent/captions.py    Whisper AI captions (optional)
agent/uploader.py    YouTube upload + stats monitor
agent/dashboard.py   Flask dashboard
agent/database.py    SQLite (topics, videos, shorts, stats)
```

"""UPLOAD ENGINE - uploads shorts to YOUR YouTube channel via official API.

6 PM job: takes all 'ready' shorts from DB and uploads them.

Setup (one time):
 1. Google Cloud Console -> create project -> enable "YouTube Data API v3"
 2. OAuth consent screen -> External -> add your gmail as test user
 3. Credentials -> Create OAuth client ID -> Desktop app
 4. Download JSON -> save as client_secrets.json in project root
 5. First run opens browser -> login with the channel's Google account
"""
import logging
from datetime import datetime

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

import config
from agent.database import get_session, Short

log = logging.getLogger("uploader")

SCOPES = ["https://www.googleapis.com/auth/youtube.upload",
          "https://www.googleapis.com/auth/youtube.readonly"]


def get_authenticated_service():
    creds = None
    if config.TOKEN_FILE.exists():
        creds = Credentials.from_authorized_user_file(str(config.TOKEN_FILE), SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not config.CLIENT_SECRETS_FILE.exists():
                raise RuntimeError(
                    "client_secrets.json missing! Google Cloud Console se OAuth "
                    "Desktop credentials download kar ke project folder mein rakhein.")
            flow = InstalledAppFlow.from_client_secrets_file(
                str(config.CLIENT_SECRETS_FILE), SCOPES)
            creds = flow.run_local_server(port=0)
        config.TOKEN_FILE.write_text(creds.to_json())
    return build("youtube", "v3", credentials=creds)


def upload_short(youtube, short: Short) -> str | None:
    body = {
        "snippet": {
            "title": short.title[:100],
            "description": (short.description or "") + "\n#Shorts",
            "tags": ["shorts", "viral", "trending"],
            "categoryId": "24",  # Entertainment
        },
        "status": {
            "privacyStatus": config.UPLOAD_PRIVACY,
            "selfDeclaredMadeForKids": False,
        },
    }
    media = MediaFileUpload(short.file_path, chunksize=-1, resumable=True,
                            mimetype="video/mp4")
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
    response = None
    while response is None:
        status, response = request.next_chunk()
        if status:
            print(f"  uploading... {int(status.progress() * 100)}%")
    return response.get("id")


def run_upload(limit: int | None = None):
    """Upload all ready shorts (optionally cap with limit)."""
    session = get_session()
    q = session.query(Short).filter_by(status="ready")
    if limit:
        q = q.limit(limit)
    shorts = q.all()
    if not shorts:
        print("[UPLOAD] No shorts ready - run edit first")
        return

    youtube = get_authenticated_service()
    for s in shorts:
        try:
            print(f"[UPLOAD] {s.title[:60]}")
            vid = upload_short(youtube, s)
            s.yt_video_id = vid
            s.status = "uploaded"
            s.uploaded_at = datetime.utcnow()
            print(f"[UPLOAD] Done: https://youtube.com/shorts/{vid}")
        except Exception as e:
            log.error("upload failed: %s", e)
            s.status = "failed"
        session.commit()
    session.close()


def run_monitor():
    """Next-day job: pull views/likes/comments for uploaded shorts."""
    session = get_session()
    uploaded = session.query(Short).filter(Short.yt_video_id.isnot(None)).all()
    if not uploaded:
        print("[MONITOR] Nothing uploaded yet")
        return
    youtube = get_authenticated_service()
    ids = [s.yt_video_id for s in uploaded]
    for chunk_start in range(0, len(ids), 50):
        chunk = ids[chunk_start:chunk_start + 50]
        stats = youtube.videos().list(part="statistics", id=",".join(chunk)).execute()
        by_id = {i["id"]: i["statistics"] for i in stats.get("items", [])}
        for s in uploaded:
            st = by_id.get(s.yt_video_id)
            if st:
                s.views = int(st.get("viewCount", 0))
                s.likes = int(st.get("likeCount", 0))
                s.comments = int(st.get("commentCount", 0))
    session.commit()
    top = sorted(uploaded, key=lambda s: s.views, reverse=True)[:5]
    print("[MONITOR] Top shorts:")
    for s in top:
        print(f"  {s.views:>8,} views | {s.likes:>6,} likes | {s.title[:50]}")
    session.close()

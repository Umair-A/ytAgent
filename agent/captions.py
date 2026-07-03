"""AI CAPTIONS - Whisper speech-to-text -> SRT subtitles.

Whisper is optional (heavy install). If it's not installed the editor
simply skips captions. To enable:
    venv\\Scripts\\pip install openai-whisper
"""
import logging
from pathlib import Path

import config

log = logging.getLogger("captions")

try:
    import whisper  # type: ignore
    _MODEL = None

    def _model():
        global _MODEL
        if _MODEL is None:
            log.info("Loading whisper model 'base' (first time takes a minute)...")
            _MODEL = whisper.load_model("base")
        return _MODEL

    HAS_WHISPER = True
except ImportError:
    HAS_WHISPER = False


def _fmt(t: float) -> str:
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    ms = int((s - int(s)) * 1000)
    return f"{int(h):02}:{int(m):02}:{int(s):02},{ms:03}"


def generate_srt(video_path: str, start: float, duration: int) -> Path | None:
    """Transcribe one segment of the video, return path to .srt (or None)."""
    if not HAS_WHISPER:
        return None
    import subprocess, tempfile
    seg = Path(tempfile.gettempdir()) / f"cap_{Path(video_path).stem}_{int(start)}.wav"
    subprocess.run(["ffmpeg", "-y", "-ss", str(start), "-t", str(duration),
                    "-i", video_path, "-ar", "16000", "-ac", "1", str(seg)],
                   capture_output=True)
    if not seg.exists():
        return None
    try:
        result = _model().transcribe(str(seg))
    except Exception as e:
        log.error("whisper failed: %s", e)
        return None
    finally:
        seg.unlink(missing_ok=True)

    srt_path = config.OUTPUT_DIR / f"{Path(video_path).stem}_{int(start)}.srt"
    lines = []
    for i, s in enumerate(result.get("segments", []), 1):
        lines.append(f"{i}\n{_fmt(s['start'])} --> {_fmt(s['end'])}\n{s['text'].strip()}\n")
    if not lines:
        return None
    srt_path.write_text("\n".join(lines), encoding="utf-8")
    return srt_path

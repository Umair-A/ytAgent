"""EDIT ENGINE - cuts videos into vertical shorts with ffmpeg.

2 PM job for every downloaded video:
  1. Cut into 30s and 60s segments
  2. Convert to vertical 9:16 (1080x1920) with blurred background
  3. Optional: burn AI captions (Whisper) if installed
  4. Optional: mix background music from music/ folder
  5. Generate thumbnail with Pillow
"""
import logging
import random
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

import config
from agent.database import get_session, SourceVideo, Short
from agent.captions import generate_srt  # returns None if whisper not installed

log = logging.getLogger("editor")

FFMPEG = "ffmpeg"
FFPROBE = "ffprobe"


def video_duration(path: str) -> float:
    out = subprocess.run(
        [FFPROBE, "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", path],
        capture_output=True, text=True)
    try:
        return float(out.stdout.strip())
    except ValueError:
        return 0.0


def _music_track():
    tracks = list(config.MUSIC_DIR.glob("*.mp3"))
    return str(random.choice(tracks)) if tracks else None


def _srt_filter_path(srt: Path) -> str:
    """Escape a Windows path for ffmpeg subtitles filter."""
    return str(srt).replace("\\", "/").replace(":", "\\:")


class VideoEditor:
    def cut_short(self, src: str, start: float, duration: int, out: Path,
                  srt: Path | None = None, music: str | None = None) -> bool:
        """Cut a segment and convert to 1080x1920 vertical with blurred bg."""
        # blurred, zoomed copy behind + original scaled to fit = classic shorts look
        fc = ("[0:v]split[a][b];"
              "[a]scale=1080:1920,boxblur=20:5[bg];"
              "[b]scale=1080:-2[fg];"
              "[bg][fg]overlay=(W-w)/2:(H-h)/2")
        if srt and srt.exists():
            fc += f",subtitles='{_srt_filter_path(srt)}':force_style='FontSize=14,Bold=1,MarginV=60'"
        fc += "[vout]"
        if music:
            # duck music under original audio
            fc += ";[1:a]volume=0.15[m];[0:a][m]amix=inputs=2:duration=first[aout]"

        cmd = [FFMPEG, "-y", "-ss", str(start), "-t", str(duration), "-i", src]
        if music:
            cmd += ["-stream_loop", "-1", "-i", music]
        cmd += ["-filter_complex", fc, "-map", "[vout]"]
        cmd += ["-map", "[aout]"] if music else ["-map", "0:a?"]
        cmd += ["-c:v", "libx264", "-preset", "fast", "-crf", "23",
                "-c:a", "aac", "-b:a", "128k", "-shortest", str(out)]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            log.error("ffmpeg failed: %s", r.stderr[-500:])
        return r.returncode == 0

    def make_thumbnail(self, video: Path, title: str, out: Path):
        """Grab a frame and stamp the title on it."""
        frame = out.with_suffix(".frame.jpg")
        subprocess.run([FFMPEG, "-y", "-ss", "1", "-i", str(video),
                        "-frames:v", "1", str(frame)],
                       capture_output=True)
        if not frame.exists():
            return None
        img = Image.open(frame)
        draw = ImageDraw.Draw(img)
        try:
            font = ImageFont.truetype("arialbd.ttf", size=int(img.height * 0.05))
        except OSError:
            font = ImageFont.load_default()
        text = title[:40]
        x, y = int(img.width * 0.05), int(img.height * 0.8)
        # outline for readability
        for dx, dy in ((-2, -2), (2, -2), (-2, 2), (2, 2)):
            draw.text((x + dx, y + dy), text, font=font, fill="black")
        draw.text((x, y), text, font=font, fill="white")
        img.save(out, "JPEG", quality=90)
        frame.unlink(missing_ok=True)
        return out


def run_edit():
    """Daily edit job: turn every un-edited source video into shorts."""
    session = get_session()
    editor = VideoEditor()
    pending = session.query(SourceVideo).filter_by(status="downloaded").all()
    if not pending:
        print("[EDIT] Nothing to edit - run download first")
        return []

    made = []
    for sv in pending:
        src = sv.file_path
        if not src or not Path(src).exists():
            sv.status = "missing"
            session.commit()
            continue

        total = video_duration(src)
        print(f"[EDIT] {sv.title[:50]}  ({total:.0f}s)")

        # AI captions once for the whole video (reused per segment offset is complex;
        # we generate per-segment srt inside generate_srt when whisper available)
        plan = ([30] * config.SHORTS_30S_COUNT) + ([60] * config.SHORTS_60S_COUNT)
        start, n = 0.0, 0
        for dur in plan:
            if start + dur > total:
                break
            out = config.OUTPUT_DIR / f"{sv.video_id}_{int(start)}_{dur}s.mp4"
            srt = generate_srt(src, start, dur)   # None if whisper missing
            ok = editor.cut_short(src, start, dur, out, srt=srt, music=_music_track())
            if ok:
                n += 1
                title = f"{sv.title[:80]} #{n}"
                thumb = config.THUMBS_DIR / (out.stem + ".jpg")
                editor.make_thumbnail(out, sv.title, thumb)
                short = Short(source_id=sv.id, file_path=str(out),
                              thumb_path=str(thumb), duration=dur, title=title,
                              description=f"{sv.title}\n\n#shorts #viral #trending")
                session.add(short)
                session.commit()
                made.append(short)
            start += dur

        sv.status = "edited"
        session.commit()

    print(f"[EDIT] {len(made)} shorts created in {config.OUTPUT_DIR}")
    session.close()
    return made

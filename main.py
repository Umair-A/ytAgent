"""AI VIRAL VIDEO AGENT - main entry point.

Usage:
  python main.py research    # find trending topic (5 AM job)
  python main.py download    # download top videos   (6 AM job)
  python main.py edit        # cut into shorts       (2 PM job)
  python main.py upload      # upload to YouTube     (6 PM job)
  python main.py monitor     # pull view stats       (next-day job)
  python main.py discover [keywords...] [--months N]
                             # competitive intel: competitor channels ranked by
                             # velocity, top videos, hype radar, growth tips
  python main.py run-once    # full pipeline right now
  python main.py start       # 24/7 scheduler (runs jobs at their times)
  python main.py dashboard   # pipeline dashboard at http://127.0.0.1:5000
  python main.py intel       # competitive intel dashboard at http://127.0.0.1:5001
"""
import logging
import sys
import time

# Windows console cp1252 crashes on emoji/Hindi titles - force UTF-8
if sys.stdout and hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(name)s %(levelname)s %(message)s")

import config


def run_once():
    from agent.research import run_research
    from agent.downloader import run_download
    from agent.editor import run_edit
    from agent.uploader import run_upload
    print("=== FULL PIPELINE ===")
    run_research()
    run_download()
    run_edit()
    run_upload()
    print("=== DONE ===")


def start_scheduler():
    from apscheduler.schedulers.blocking import BlockingScheduler
    from agent.research import run_research
    from agent.downloader import run_download
    from agent.editor import run_edit
    from agent.uploader import run_upload, run_monitor

    sched = BlockingScheduler()
    sched.add_job(run_research, "cron", hour=config.RESEARCH_HOUR, id="research")
    sched.add_job(run_download, "cron", hour=config.DOWNLOAD_HOUR, id="download")
    sched.add_job(run_edit, "cron", hour=config.EDIT_HOUR, id="edit")
    sched.add_job(run_upload, "cron", hour=config.UPLOAD_HOUR, id="upload")
    sched.add_job(run_monitor, "cron", hour=config.MONITOR_HOUR, id="monitor")
    print("Scheduler started. Jobs:")
    print(f"  {config.RESEARCH_HOUR:02d}:00  research (trending topics)")
    print(f"  {config.DOWNLOAD_HOUR:02d}:00  download (top videos)")
    print(f"  {config.EDIT_HOUR:02d}:00  edit (cut into shorts)")
    print(f"  {config.UPLOAD_HOUR:02d}:00  upload (YouTube)")
    print(f"  {config.MONITOR_HOUR:02d}:00  monitor (stats)")
    print("Ctrl+C to stop.")
    try:
        sched.start()
    except (KeyboardInterrupt, SystemExit):
        print("Stopped.")


COMMANDS = {
    "research": lambda: __import__("agent.research", fromlist=["x"]).run_research(),
    "download": lambda: __import__("agent.downloader", fromlist=["x"]).run_download(),
    "edit": lambda: __import__("agent.editor", fromlist=["x"]).run_edit(),
    "upload": lambda: __import__("agent.uploader", fromlist=["x"]).run_upload(),
    "monitor": lambda: __import__("agent.uploader", fromlist=["x"]).run_monitor(),
    "discover": lambda: __import__("agent.discover", fromlist=["x"]).run_discover(
        sys.argv[2:] or None),
    "run-once": run_once,
    "start": start_scheduler,
    "dashboard": lambda: __import__("agent.dashboard", fromlist=["x"]).run_dashboard(),
    "intel": lambda: __import__("agent.intel_dashboard", fromlist=["x"]).run_intel_dashboard(),
}


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd not in COMMANDS:
        print(__doc__)
        sys.exit(1)
    COMMANDS[cmd]()

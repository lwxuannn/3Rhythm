#!/usr/bin/env python3
"""
3Rhythm Simulator - copy your latest simulator code into online_demo/ (the folder Render runs).

Render deploys online_demo/ from the main branch. After you change anything in sim_demo/
(or dashboard/echobin_db.py, echobin_telegram.py or echobin_core/), run this, then commit and push to main:

  python sim_demo/deploy/sync_online_demo.py          # copy the changes
  python sim_demo/deploy/sync_online_demo.py --check  # only report what is out of date

SIMULATION ONLY: copies a fixed list of files, so firmware, secrets.h, passwords,
recordings and Telegram settings are never included. The bot token and chat id live only
in Render's environment settings.
"""
import filecmp
import shutil
import sys
from pathlib import Path

SIM = Path(__file__).resolve().parent.parent
ROOT = SIM.parent
OUT = ROOT / "online_demo"

FILES = {                                    # source -> path inside online_demo/
    ROOT / "model_v2.joblib": "model_v2.joblib",
    ROOT / "dashboard" / "echobin_db.py": "dashboard/echobin_db.py",
    ROOT / "echobin_telegram.py": "echobin_telegram.py",   # the bot CODE only, no token
    SIM / "sim_server.py": "sim_demo/sim_server.py",
    SIM / "sim_classifier.py": "sim_demo/sim_classifier.py",
    SIM / "sim_trainer.py": "sim_demo/sim_trainer.py",
    SIM / "check_samples.py": "sim_demo/check_samples.py",
    SIM / "index.html": "sim_demo/index.html",
}
for f in sorted((ROOT / "echobin_core").glob("*.py")):   # shared services (no secrets)
    FILES[f] = f"echobin_core/{f.name}"
for m in ("glass", "metal", "paper", "plastic"):
    for w in sorted((SIM / "samples" / m).glob("*.wav")):
        FILES[w] = f"sim_demo/samples/{m}/{w.name}"


def main():
    check = "--check" in sys.argv
    stale = []
    for src, rel in FILES.items():
        if not src.is_file():
            sys.exit(f"Missing {src}")
        dst = OUT / rel
        if dst.is_file() and filecmp.cmp(src, dst, shallow=False):
            continue
        stale.append(rel)
        if not check:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
    if not stale:
        print("online_demo/ is up to date.")
    elif check:
        print("Out of date in online_demo/ (run without --check to copy):\n  " + "\n  ".join(stale))
        sys.exit(1)
    else:
        print("Copied into online_demo/:\n  " + "\n  ".join(stale) + "\nNow commit and push to main; Render redeploys by itself.")


if __name__ == "__main__":
    main()

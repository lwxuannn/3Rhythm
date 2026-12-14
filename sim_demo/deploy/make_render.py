#!/usr/bin/env python3
"""
EchoBin simulation - put together the folder to deploy on Render (free web service).
SIMULATION ONLY: copies a fixed list of files, so firmware, secrets.h, passwords,
recordings and Telegram settings are never included.

  python sim_demo/deploy/make_render.py
  -> sim_demo/deploy/render_bundle/   (push this folder to its own GitHub repo,
                                       then create a Render Blueprint from it)

The model in sim_demo/models/active_model.txt (the one picked on the page) is the
default online; model_v2.joblib is always included too.
"""
import shutil
import sys
from pathlib import Path

DEPLOY = Path(__file__).resolve().parent
SIM = DEPLOY.parent
ROOT = SIM.parent
OUT = DEPLOY / "render_bundle"
R = DEPLOY / "render"

FILES = {                                    # source -> path inside the bundle
    R / "render.yaml": "render.yaml",
    R / "requirements.txt": "requirements.txt",
    R / "README.md": "README.md",
    R / "yamnet_embed_1s.tflite": "yamnet/yamnet_embed_1s.tflite",
    ROOT / "model_v2.joblib": "model_v2.joblib",
    ROOT / "dashboard" / "echobin_db.py": "dashboard/echobin_db.py",
    SIM / "sim_server.py": "sim_demo/sim_server.py",
    SIM / "sim_classifier.py": "sim_demo/sim_classifier.py",
    SIM / "sim_trainer.py": "sim_demo/sim_trainer.py",
    SIM / "check_samples.py": "sim_demo/check_samples.py",
    SIM / "index.html": "sim_demo/index.html",
}


def main():
    if OUT.exists():
        shutil.rmtree(OUT)
    for src, rel in FILES.items():
        if not src.is_file():
            sys.exit(f"Missing {src}")
        (OUT / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, OUT / rel)
    (OUT / ".gitignore").write_text("__pycache__/\nsim_demo/SIMULATED_DATA*/\nsim_demo/live_recordings/\n")
    n = 0
    for m in ("glass", "metal", "paper", "plastic"):
        for w in sorted((SIM / "samples" / m).glob("*.wav")):
            dst = OUT / "sim_demo" / "samples" / m / w.name
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(w, dst)
            n += 1
    model = "model_v2.joblib"
    active = SIM / "models" / "active_model.txt"
    if active.exists():
        name = active.read_text().strip()
        src = SIM / "models" / name
        if name != model and src.is_file():
            (OUT / "sim_demo" / "models").mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, OUT / "sim_demo" / "models" / name)
            if src.with_suffix(".json").is_file():
                shutil.copy2(src.with_suffix(".json"), OUT / "sim_demo" / "models" / (src.stem + ".json"))
            (OUT / "sim_demo" / "models" / "active_model.txt").write_text(name)
            model = name
    size = sum(f.stat().st_size for f in OUT.rglob("*") if f.is_file()) / 1e6
    print(f"Ready: {OUT}\n  {n} sample WAVs, default model {model}, {size:.1f} MB in total")


if __name__ == "__main__":
    main()

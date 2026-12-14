#!/usr/bin/env python3
"""
EchoBin simulation - check that every recorded WAV in sim_demo/samples/<material>/
still goes to the right bin (SIMULATION / DEMO TOOL).

Uses the same classifier and the same model choice as sim_server.py
(--model, else the model in models/active_model.txt, else model_v2.joblib).
Exits with code 1 if any sample ends in the wrong bin, so the online build
(sim_demo/deploy/Dockerfile) stops instead of publishing a broken demo.

  python sim_demo/check_samples.py
  python sim_demo/check_samples.py --model model_v2.joblib
"""
import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from sim_classifier import ModelClassifier, to_bin  # noqa: E402
import sim_trainer  # noqa: E402

ROOT = HERE.parent
ORIGINAL_MODEL = ROOT / "model_v2.joblib"


def default_model():
    active = sim_trainer.MODELS_DIR / "active_model.txt"
    if active.exists():
        p = sim_trainer.MODELS_DIR / active.read_text().strip()
        if p.is_file():
            return p
    return ORIGINAL_MODEL


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=None)
    args = ap.parse_args()
    model = Path(args.model) if args.model else default_model()
    clf = ModelClassifier(model)
    wavs = sorted(p for p in (HERE / "samples").glob("*/*.wav")
                  if p.parent.name in ("glass", "metal", "paper", "plastic"))
    if not wavs:
        print("No labelled WAVs in sim_demo/samples/<material>/")
        return 1
    wrong = 0
    for p in wavs:
        r = clf.classify(p)
        b = to_bin(r["predicted"], r["confidence"])
        ok = b == p.parent.name
        wrong += not ok
        print(f"{'OK   ' if ok else 'WRONG'} {p.parent.name}/{p.name:26s} -> {r['predicted']:8s} "
              f"{r['confidence']:4.0%}  bin {b}")
    print(f"\n{len(wavs) - wrong}/{len(wavs)} samples sorted correctly with {model.name}")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())

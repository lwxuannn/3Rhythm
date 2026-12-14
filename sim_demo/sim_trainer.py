"""
EchoBin simulation - "Teach the model" retraining (SIMULATION / DEMO TOOL).

Builds a NEW model from:
  * base clips:  the recorded WAVs in sim_demo/samples/<material>/ (phone
                 recordings with ~10 drops each), split into 1-second clips the
                 same way the training notebook does (find_peaks on the RMS
                 envelope, start 0.1 s before the peak)
  * your drops:  live-mic drops you recorded and labelled on the demo page,
                 saved in sim_demo/training_live/<material>/*.wav

Features and model type are the same as model_v2 (20 MFCC mean+std, ZCR,
spectral centroid, abs max + YAMNet mean embedding -> StandardScaler +
LogisticRegression, class_weight="balanced").

Accuracy is measured honestly on drops the model did NOT train on:
  * "before": the current model on all your labelled drops (it never saw them)
  * "after":  5-fold cross-validation over your labelled drops (each fold is
              trained without the drops it is tested on)
Note: if you dropped the same items many times, this is accuracy on those
items. Test with other items too.

The new model is saved as sim_demo/models/model_custom_<time>.joblib.
model_v2.joblib is never changed.
"""
import json
import time
from pathlib import Path

import numpy as np

SR = 16000
HOP = 128
MATERIALS = ["glass", "metal", "paper", "plastic"]
MIN_PER_CLASS = 5          # refuse to train with fewer labelled drops than this
GOOD_PER_CLASS = 15        # what we recommend

HERE = Path(__file__).resolve().parent
BASE_DIR = HERE / "samples"
LIVE_TRAIN_DIR = HERE / "training_live"
MODELS_DIR = HERE / "models"
CACHE_FILE = HERE / "training_cache" / "features.joblib"


def counts():
    return {m: len(list((LIVE_TRAIN_DIR / m).glob("*.wav"))) for m in MATERIALS}


def _split_recording(clf, path):
    """Notebook method: one 1-second clip per impact in a long recording."""
    from scipy.signal import find_peaks
    y = clf.load_audio(path)
    env = clf.librosa.feature.rms(y=y, frame_length=512, hop_length=HOP)[0]
    thr = max(float(np.median(env)) * 8, 0.01)
    peaks, _ = find_peaks(env, height=thr, distance=int(0.5 * SR / HOP))
    clips = []
    for p in peaks:
        s = max(0, int(p) * HOP - int(0.1 * SR))
        c = y[s:s + SR]
        if len(c) == SR:
            clips.append(c)
    return clips


def _features_cached(clf, cache, key, make_clips):
    """cache[key] = (mtime, [feature vectors]); recompute only when the file changed."""
    path = Path(key)
    mtime = path.stat().st_mtime
    hit = cache.get(key)
    if hit and hit[0] == mtime:
        return hit[1]
    feats = [clf.feature_vector(c) for c in make_clips()]
    cache[key] = (mtime, feats)
    return feats


def collect(clf, progress=print):
    import joblib
    cache = {}
    if CACHE_FILE.exists():
        try:
            cache = joblib.load(CACHE_FILE)
        except Exception:
            cache = {}

    Xb, yb = [], []
    for m in MATERIALS:
        for f in sorted((BASE_DIR / m).glob("*.wav")):
            feats = _features_cached(clf, cache, str(f), lambda f=f: _split_recording(clf, f))
            Xb += feats
            yb += [m] * len(feats)
    progress(f"Base recordings: {len(yb)} clips")

    Xl, yl, names = [], [], []
    for m in MATERIALS:
        for f in sorted((LIVE_TRAIN_DIR / m).glob("*.wav")):
            feats = _features_cached(clf, cache, str(f),
                                     lambda f=f: [clf._cut_clip(clf.load_audio(f))[0]])
            Xl += feats
            yl += [m] * len(feats)
            names.append(f"{m}/{f.name}")
    progress(f"Your labelled drops: {len(yl)}")

    CACHE_FILE.parent.mkdir(exist_ok=True)
    joblib.dump(cache, CACHE_FILE)
    return (np.array(Xb), np.array(yb), np.array(Xl), np.array(yl), names)


def _new_pipe():
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    return make_pipeline(StandardScaler(),
                         LogisticRegression(max_iter=2000, class_weight="balanced"))


def _fit(recipe, Xb, yb, Xl, yl):
    """recipe 'mix': base clips + your drops (your drops count as much as all base clips
    together); recipe 'live': your drops only."""
    pipe = _new_pipe()
    if recipe == "live" or len(yb) == 0:
        pipe.fit(Xl, yl)
        return pipe
    X = np.vstack([Xb, Xl])
    y = np.concatenate([yb, yl])
    w = np.concatenate([np.ones(len(yb)), np.full(len(yl), len(yb) / max(1, len(yl)))])
    pipe.fit(X, y, logisticregression__sample_weight=w)
    return pipe


def _report(y_true, y_pred):
    acc = float(np.mean(y_true == y_pred)) if len(y_true) else 0.0
    per = {m: (float(np.mean(y_pred[y_true == m] == m)) if np.any(y_true == m) else None)
           for m in MATERIALS}
    confusion = {t: {p: int(np.sum((y_true == t) & (y_pred == p))) for p in MATERIALS}
                 for t in MATERIALS}
    return {"accuracy": acc, "per_class": per, "confusion": confusion}


def retrain(clf, progress=print):
    from sklearn.model_selection import StratifiedKFold
    import joblib

    c = counts()
    short = [m for m in MATERIALS if c[m] < MIN_PER_CLASS]
    if short:
        return {"ok": False, "error": "Record at least %d drops for: %s (you have %s)." % (
            MIN_PER_CLASS, ", ".join(short), ", ".join(f"{m} {c[m]}" for m in short))}

    t0 = time.time()
    Xb, yb, Xl, yl, names = collect(clf, progress)

    # BEFORE: the model in use right now, on all your drops (it never trained on them)
    old_name = clf.model_path.name
    # (model_v2 was trained with numbers 0-3 as labels, so map through clf.classes)
    old_pred = np.array([clf.classes[i] for i in clf.model.predict_proba(Xl).argmax(axis=1)])
    before = _report(yl, old_pred)
    before["model"] = old_name

    # AFTER: cross-validated, so every drop is predicted by a model that did not see it
    k = int(min(5, min(c.values())))
    skf = StratifiedKFold(n_splits=k, shuffle=True, random_state=0)
    preds = {"mix": np.empty(len(yl), dtype=object), "live": np.empty(len(yl), dtype=object)}
    for tr, te in skf.split(Xl, yl):
        for recipe in preds:
            preds[recipe][te] = _fit(recipe, Xb, yb, Xl[tr], yl[tr]).predict(Xl[te])
    scores = {r: _report(yl, p.astype(str)) for r, p in preds.items()}
    recipe = "mix" if scores["mix"]["accuracy"] >= scores["live"]["accuracy"] else "live"
    after = scores[recipe]
    progress(f"Held-out accuracy: before {before['accuracy']:.0%}  after {after['accuracy']:.0%} "
             f"(mix {scores['mix']['accuracy']:.0%}, your-drops-only {scores['live']['accuracy']:.0%})")

    # Final model: same recipe, trained on everything
    final = _fit(recipe, Xb, yb, Xl, yl)
    MODELS_DIR.mkdir(exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    out = MODELS_DIR / f"model_custom_{stamp}.joblib"
    info = {
        "created": time.strftime("%Y-%m-%d %H:%M:%S"),
        "recipe": recipe,
        "recipe_text": ("base recordings + your drops" if recipe == "mix" else "your drops only"),
        "base_clips": int(len(yb)),
        "your_drops": c,
        "before": before,
        "after": after,
        "after_mix": scores["mix"]["accuracy"],
        "after_live_only": scores["live"]["accuracy"],
        "folds": k,
        "note": "SIMULATION demo model. Accuracy = cross-validated on your labelled drops.",
    }
    joblib.dump({"model4": final, "classes": [str(c) for c in final.classes_], "info": info}, out)
    out.with_suffix(".json").write_text(json.dumps(info, indent=2))
    info.update({"ok": True, "file": out.name, "seconds": round(time.time() - t0, 1)})
    progress(f"Saved {out.name} in {info['seconds']} s")
    return info


def list_models(root_model, active_path):
    """model_v2.joblib first, then every custom model, newest first."""
    out = [{"file": root_model.name, "label": f"{root_model.name} (original)", "accuracy": None,
            "active": Path(active_path).resolve() == root_model.resolve()}]
    for p in sorted(MODELS_DIR.glob("model_custom_*.joblib"), reverse=True):
        acc = None
        j = p.with_suffix(".json")
        if j.exists():
            try:
                acc = json.loads(j.read_text())["after"]["accuracy"]
            except Exception:
                pass
        out.append({"file": p.name, "label": p.stem, "accuracy": acc,
                    "active": Path(active_path).resolve() == p.resolve()})
    return out

"""
EchoBin simulation - classifier for recorded WAV files.

This is a copy of the feature code inside `echobin_host.py live`
(features, yam_embed, predict, cut_clip). It is copied, not imported, because
those functions are nested inside cmd_live() and this demo must not edit the
production host script. If the training notebook or echobin_host.py changes
its features, change them here too.

Two modes:
  model     loads ../model_v2.joblib + YAMNet and really classifies the WAV.
  scripted  no AI runs. The label comes from the sample's folder name
            (samples/glass/... -> glass). Used only when the model packages
            are missing or --scripted is passed. The page shows this clearly.
"""
from pathlib import Path

import numpy as np

SR = 16000
CONF_MIN = 0.40          # same as echobin_host.py: below this -> reject bin
MATERIALS = ["glass", "metal", "paper", "plastic"]


class ModelClassifier:
    mode = "model"

    def __init__(self, model_path):
        import joblib
        import librosa
        import tensorflow_hub as hub

        self.librosa = librosa
        self.load_model(model_path)
        print("Loading YAMNet (first run downloads it)...")
        self.yamnet = hub.load("https://tfhub.dev/google/yamnet/1")

    def load_model(self, model_path):
        """Load (or switch to) a model bundle. YAMNet stays loaded."""
        import joblib
        bundle = joblib.load(model_path)
        self.model, self.classes = bundle["model4"], list(bundle["classes"])
        self.model_path = Path(model_path)
        print(f"Model: {self.model_path.name}  classes: {self.classes}")

    # ---- must match the training notebook / echobin_host.py exactly ----
    def _features(self, clip):
        lr = self.librosa
        mfcc = lr.feature.mfcc(y=clip, sr=SR, n_mfcc=20)
        return np.concatenate([
            mfcc.mean(axis=1), mfcc.std(axis=1),
            [lr.feature.zero_crossing_rate(clip).mean(),
             lr.feature.spectral_centroid(y=clip, sr=SR).mean(),
             np.abs(clip).max()]
        ])

    def _yam_embed(self, clip):
        _, emb, _ = self.yamnet(clip.astype(np.float32))
        return emb.numpy().mean(axis=0)

    def _cut_clip(self, seg):
        env = self.librosa.feature.rms(y=seg, frame_length=512, hop_length=128)[0]
        s = int(env.argmax()) * 128 - int(0.1 * SR)
        s = max(0, min(s, len(seg) - SR))
        return seg[s:s + SR], s

    def load_audio(self, wav_path):
        audio, _ = self.librosa.load(str(wav_path), sr=SR, mono=True)
        if len(audio) < SR:                       # pad short files to 1 s
            audio = np.pad(audio, (0, SR - len(audio)))
        return audio.astype(np.float32)

    def feature_vector(self, clip):
        """The 1067 numbers the model sees: 43 hand-made features + YAMNet embedding."""
        return np.concatenate([self._features(clip), self._yam_embed(clip)])

    def classify(self, wav_path, folder_label=None):
        clip, start = self._cut_clip(self.load_audio(wav_path))
        x = self.feature_vector(clip).reshape(1, -1)
        probs = self.model.predict_proba(x)[0]
        i = int(probs.argmax())
        return {
            "predicted": self.classes[i],
            "confidence": float(probs[i]),
            "probs": {c: float(p) for c, p in zip(self.classes, probs)},
            "clip_start_s": start / SR,
        }


class ScriptedClassifier:
    """No AI. Returns the folder label so the animation can still be shown."""
    mode = "scripted"

    def classify(self, wav_path, folder_label=None):
        label = folder_label if folder_label in MATERIALS else "reject"
        conf = 1.0 if label in MATERIALS else 0.0
        probs = {c: (1.0 if c == label else 0.0) for c in MATERIALS}
        return {"predicted": label, "confidence": conf, "probs": probs, "clip_start_s": 0.0}


def load_classifier(model_path, force_scripted=False):
    """Returns (classifier, reason). Falls back to scripted mode if the model can't load."""
    if force_scripted:
        return ScriptedClassifier(), "--scripted was passed"
    try:
        return ModelClassifier(model_path), f"{Path(model_path).name} + YAMNet loaded"
    except Exception as exc:  # missing package, missing model, no internet for YAMNet
        reason = f"model could not load ({type(exc).__name__}: {exc})"
        print("WARNING:", reason)
        print("Falling back to SCRIPTED mode: labels come from the sample folder name.")
        return ScriptedClassifier(), reason


def to_bin(predicted, confidence):
    return predicted if confidence >= CONF_MIN else "reject"

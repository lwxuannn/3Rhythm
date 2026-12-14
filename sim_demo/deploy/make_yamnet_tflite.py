#!/usr/bin/env python3
"""
EchoBin simulation - make yamnet_embed_1s.tflite (run once; needs TensorFlow).

Takes the official YAMNet weights (storage.googleapis.com/audioset/yamnet.h5) and
the official YAMNet Keras code (github.com/tensorflow/models, research/audioset/yamnet)
and saves a TensorFlow Lite file that returns YAMNet's embeddings for a 1-second,
16 kHz clip. The small online server uses it instead of TensorFlow + tfhub.dev.

  python sim_demo/deploy/make_yamnet_tflite.py
  -> sim_demo/deploy/render/yamnet_embed_1s.tflite
"""
import sys
import tempfile
import urllib.request
from pathlib import Path

OUT = Path(__file__).resolve().parent / "render" / "yamnet_embed_1s.tflite"
CODE = "https://raw.githubusercontent.com/tensorflow/models/master/research/audioset/yamnet/"
WEIGHTS = "https://storage.googleapis.com/audioset/yamnet.h5"


def main():
    import tensorflow as tf
    tmp = Path(tempfile.mkdtemp())
    for name in ("yamnet.py", "params.py", "features.py"):
        urllib.request.urlretrieve(CODE + name, tmp / name)
    urllib.request.urlretrieve(WEIGHTS, tmp / "yamnet.h5")
    sys.path.insert(0, str(tmp))
    import params
    import yamnet
    model = yamnet.yamnet_frames_model(params.Params())
    model.load_weights(str(tmp / "yamnet.h5"))

    @tf.function(input_signature=[tf.TensorSpec([16000], tf.float32)])
    def embed(wave):
        _, emb, _ = model(wave)
        return {"embeddings": emb}

    conv = tf.lite.TFLiteConverter.from_concrete_functions([embed.get_concrete_function()], model)
    conv.target_spec.supported_ops = [tf.lite.OpsSet.TFLITE_BUILTINS]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_bytes(conv.convert())
    print("Saved", OUT)


if __name__ == "__main__":
    main()

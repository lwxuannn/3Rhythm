#!/usr/bin/env python3
"""
3Rhythm - laptop side.

Receives the microphone audio streamed by the ESP32 (UDP port 5005) and can:

  monitor   show the live sound level (check that the mic works)
  record    record a long WAV from the ESP32 mic into raw/<label>/ for training
  live      detect impacts, classify them with model_v2.joblib, and tell the
            ESP32 which bin to open
  cmd       send one command to the ESP32 (calibrate servos, test, ping)

Examples
  python echobin_host.py monitor
  python echobin_host.py record --label glass --item bottle1
  python echobin_host.py cmd "SERVOS 45 135 90"
  python echobin_host.py cmd TEST
  python echobin_host.py live --dry-run        (classify only, servos stay still)
  python echobin_host.py live                  (classify and sort)

Install:  pip install numpy librosa joblib scikit-learn==1.6.1 tensorflow tensorflow-hub
(monitor, record and cmd only need numpy.)
The bundled model was serialized with scikit-learn 1.6.1; use that version
for `live` to avoid scikit-learn model compatibility warnings.
Allow Python through the firewall for incoming UDP ports 5005 and 5007 if asked.
For Telegram alerts to the workers (full, reminder, emptied, and /status), set
ECHOBIN_TELEGRAM_BOT_TOKEN and ECHOBIN_TELEGRAM_CHAT_ID before running `live`.
Setup steps are at the top of echobin_telegram.py, which must sit next to this file.

`live` writes everything through the shared services (echobin_core/) into echobin.db in
ECHOBIN_DATA_DIR (default: this folder), the same database the dashboard reads:
detections with a detection id and all class scores, an audit trail per item, bin readings,
alerts, Telegram delivery results, and heartbeats for the System page. detections.csv and
bin_levels.csv are still written as plain logs (with the detection id as an extra column).
The ESP32 reports "SORTED <bin>" when its servo sequence has finished; that is recorded as
the sort confirmation (it proves the servos ran, not that the item fell in).
"""
import argparse
import csv
import os
import queue
import socket
import struct
import threading
import time
import urllib.parse
import urllib.request
import wave
from pathlib import Path

import numpy as np

from echobin_core import services
from echobin_core.config import BIN_ORDER, data_dir, settings
from echobin_core.store import Store
from echobin_telegram import WorkerNotifier

AUDIO_PORT = 5005
CMD_PORT = 5006
TELEMETRY_PORT = 5007
SR = 16000
BLOCK = 512

MIN_THRESHOLD = 0.01    # same floor as the training cutter
BG_MULTIPLIER = 8       # an impact must be this many times louder than the background
CONF_MIN = settings.conf_min   # below this confidence the item goes to the reject bin (0.40)
SORT_COOLDOWN = 5.5     # chute, doors, 3 s drop, close, and return cycle
LOG_FILE = "detections.csv"
LEVEL_LOG_FILE = "bin_levels.csv"
BEAT_EVERY = 5          # seconds between heartbeats written for a busy stream


def data_path(name):
    return str(Path(data_dir()) / name)


class Beat:
    """Writes a component's heartbeat at most every BEAT_EVERY seconds."""

    def __init__(self, store, component, detail):
        self.store, self.component, self.detail, self.last = store, component, detail, 0.0

    def __call__(self, detail=None):
        if self.store is None or time.time() - self.last < BEAT_EVERY:
            return
        self.last = time.time()
        try:
            services.heartbeat(self.store, self.component, "ok", detail or self.detail)
        except Exception as exc:
            print(f"Could not record the {self.component} heartbeat ({type(exc).__name__}: {exc})")


class TelemetryReceiver(threading.Thread):
    """Receives bin level updates, full alerts and sort confirmations from the ESP32."""

    def __init__(self, store=None):
        super().__init__(daemon=True)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("0.0.0.0", TELEMETRY_PORT))
        self.store = store or Store(data_path("echobin.db"))
        self.notifier = WorkerNotifier.from_env(store=self.store)   # Telegram for the workers
        self.notifier.log_file = data_path("telegram_alerts.csv")
        self.notifier.start()
        self.esp32_beat = Beat(self.store, "esp32", "Sending bin readings")
        self.last_stored = {}                      # bin -> (minute, percent) last written

    def _keep(self, kind, bin_name, percent, stamp):
        """Store one LEVEL reading per bin per minute, or at once when it changed (the
        firmware reports every 5 s). FULL records are always stored."""
        if kind == "FULL":
            return True
        key = (stamp[:16], percent)
        last = self.last_stored.get(bin_name)
        if last and last[0] == key[0] and last[1] == percent:
            return False
        self.last_stored[bin_name] = key
        return True

    def handle(self, message, writer=None):
        parts = message.split()
        if len(parts) == 2 and parts[0] == "SORTED":
            uid = services.confirm_sort(self.store, parts[1].lower())
            print(f"ESP32: servo sequence finished for {parts[1]}"
                  + (f" (detection {uid})" if uid else " (no matching command)"))
            self.esp32_beat()
            return
        if len(parts) != 4 or parts[0] not in ("LEVEL", "FULL"):
            print("ESP32 telemetry:", message)
            return
        kind, bin_name, percent, distance = parts
        try:
            percent_value, distance_value = int(percent), int(distance)
        except ValueError:
            print("Invalid ESP32 telemetry:", message)
            return
        bin_name = bin_name.lower()
        if bin_name not in BIN_ORDER or not 0 <= percent_value <= 100:
            print("Ignored ESP32 telemetry with an unknown bin or a percent outside 0-100:",
                  message)
            return
        self.esp32_beat()
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        keep = self._keep(kind, bin_name, percent_value, stamp)
        uid = services.new_uid("L") if keep else ""
        if writer is not None:
            writer.writerow([stamp, kind, bin_name, percent_value, distance_value, uid])
        print(f"{kind}: {bin_name} bin {percent_value}% ({distance_value} mm)")
        try:
            decision = services.record_level(
                self.store, bin_name, percent_value, distance_value, kind=kind,
                engine=self.notifier.engine, source="hardware", uid=uid or None,
                write_row=keep)
        except Exception as exc:
            services.report_error(self.store, "database", f"Bin reading not stored: {exc}")
            return
        if decision:
            print(f"Alert #{decision[1]}: {decision[0]} message queued for the {bin_name} bin")
            self.notifier.wake()

    def run(self):
        path = data_path(LEVEL_LOG_FILE)
        new_file = not Path(path).exists()
        with open(path, "a", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            if new_file:
                writer.writerow(["time", "type", "bin", "percent", "distance_mm", "uid"])
            while True:
                data, _ = self.sock.recvfrom(512)
                try:
                    self.handle(data.decode("ascii", errors="replace").strip(), writer)
                    f.flush()
                except Exception as exc:           # one bad message must not stop telemetry
                    services.report_error(self.store, "esp32",
                                          f"Telemetry not handled ({type(exc).__name__}: {exc})")


# ----------------------------------------------------------------- receiving
class AudioReceiver(threading.Thread):
    """Receives UDP audio packets: 4-byte sequence number + int16 samples."""

    def __init__(self, store=None):
        super().__init__(daemon=True)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
        self.sock.bind(("0.0.0.0", AUDIO_PORT))
        self.q = queue.Queue()
        self.esp_ip = None
        self.lost = 0
        self._last = None
        self.audio_beat = Beat(store, "audio", "Receiving the microphone stream")
        self.esp32_beat = Beat(store, "esp32", "Streaming audio")

    def run(self):
        while True:
            data, addr = self.sock.recvfrom(4096)
            if len(data) < 8:
                continue
            n = (len(data) - 4) // 2
            seq = struct.unpack_from("<I", data, 0)[0]
            pcm = np.frombuffer(data, dtype="<i2", count=n, offset=4).astype(np.float32) / 32768.0
            self.esp_ip = addr[0]
            if self._last is not None:
                gap = (seq - self._last - 1) & 0xFFFFFFFF
                if 0 < gap < 20:                       # fill small gaps with silence
                    self.lost += gap
                    for _ in range(gap):
                        self.q.put(np.zeros(BLOCK, dtype=np.float32))
            self._last = seq
            self.q.put(pcm)
            self.audio_beat(f"Receiving the microphone stream from {addr[0]} "
                            f"({self.lost} packets lost so far)")
            self.esp32_beat()


def start_receiver(store=None):
    rx = AudioReceiver(store)
    rx.start()
    return rx


def get_block(rx, timeout=1.0):
    try:
        return rx.q.get(timeout=timeout)
    except queue.Empty:
        print("No audio received. Check: ESP32 powered, Wi-Fi name/password, "
              "same network as this laptop, firewall allows UDP 5005.")
        return None


def wait_for_esp(rx, timeout=15):
    print("Waiting for the ESP32 audio stream...")
    t_end = time.time() + timeout
    while rx.esp_ip is None and time.time() < t_end:
        time.sleep(0.1)
    if rx.esp_ip is None:
        raise SystemExit("No audio from the ESP32. Check Wi-Fi, power and firewall (UDP 5005).")
    print("ESP32 found at", rx.esp_ip)
    return rx.esp_ip


def rms(x):
    return float(np.sqrt(np.mean(np.square(x))))


def calibrate(rx, seconds=2.0):
    print(f"Measuring background noise ({seconds:.0f} s, stay quiet)...")
    levels, t_end = [], time.time() + seconds
    while time.time() < t_end:
        blk = get_block(rx)
        if blk is not None:
            levels.append(rms(blk))
    if not levels:
        raise SystemExit("No audio received during calibration.")
    thr = max(float(np.median(levels)) * BG_MULTIPLIER, MIN_THRESHOLD)
    print(f"Impact threshold: {thr:.4f}")
    return thr


def send_cmd(ip, text, wait_reply=False, timeout=5.0):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    try:
        s.sendto(text.encode(), (ip, CMD_PORT))
        if wait_reply:
            try:
                data, _ = s.recvfrom(256)
                return data.decode(errors="ignore")
            except socket.timeout:
                return None
    finally:
        s.close()
    return None


# ------------------------------------------------------------------ monitor
def cmd_monitor(args):
    rx = start_receiver()
    wait_for_esp(rx)
    print("Level meter (Ctrl+C to stop). Tap or drop something near the mic.")
    peak, t_last = 0.0, time.time()
    try:
        while True:
            blk = get_block(rx)
            if blk is None:
                continue
            peak = max(peak, float(np.abs(blk).max()))
            if time.time() - t_last >= 0.25:
                bar = "#" * int(min(peak, 1.0) * 50)
                warn = "  CLIPPING! lower MIC_GAIN" if peak > 0.98 else ""
                print(f"{peak:5.2f} |{bar}{warn}")
                peak, t_last = 0.0, time.time()
    except KeyboardInterrupt:
        print("\nStopped. packets lost:", rx.lost)


# ------------------------------------------------------------------- record
def cmd_record(args):
    rx = start_receiver()
    wait_for_esp(rx)
    out_dir = Path(args.raw_dir) / args.label
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"esp32_{args.item}.wav"
    if out.exists():
        out = out_dir / f"esp32_{args.item}_{int(time.time())}.wav"

    thr = calibrate(rx)
    print(f"Recording '{args.label}' item '{args.item}'. Drop the item about 10 times, "
          "waiting 2 seconds between drops. Ctrl+C to stop and save.\n")

    frames, drops, cooldown = [], 0, 0.0
    peak, t_last = 0.0, time.time()
    try:
        while True:
            blk = get_block(rx)
            if blk is None:
                continue
            frames.append(blk)
            now = time.time()
            peak = max(peak, float(np.abs(blk).max()))
            if now > cooldown and rms(blk) > thr:
                drops += 1
                cooldown = now + 0.5
            if now - t_last >= 2:
                warn = "  <- CLIPPING, lower MIC_GAIN" if peak > 0.98 else ""
                print(f"drops detected: {drops}   peak level: {peak:.2f}   "
                      f"packets lost: {rx.lost}{warn}")
                peak, t_last = 0.0, now
    except KeyboardInterrupt:
        pass

    if not frames:
        raise SystemExit("Nothing recorded.")
    audio = np.concatenate(frames)
    pcm = np.clip(audio * 32767, -32768, 32767).astype("<i2")
    with wave.open(str(out), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm.tobytes())
    print(f"\nSaved {out}  ({len(audio) / SR:.1f} s, {drops} drops detected)")
    print(f"Upload it to Google Drive: trash_sound/raw/{args.label}/")


# --------------------------------------------------------------------- live
def save_clip(folder, uid, clip):
    """The 1-second clip the model heard, for the verified dataset (only with --save-clips;
    the folder is git-ignored: recordings are never committed)."""
    Path(folder).mkdir(parents=True, exist_ok=True)
    path = Path(folder) / f"{uid}.wav"
    pcm = np.clip(clip * 32767, -32768, 32767).astype("<i2")
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm.tobytes())
    return str(path)


def service_loop(store, dry_run):
    """Host heartbeat every 30 s, and sort commands the ESP32 never confirmed."""
    while True:
        try:
            services.heartbeat(store, "host", "ok",
                               "echobin_host.py live is running" + (" (dry run)" if dry_run else ""))
            if not dry_run:
                services.expire_unconfirmed(store)
        except Exception as exc:
            print(f"Host status could not be recorded ({type(exc).__name__}: {exc})")
        time.sleep(30)


def cmd_live(args):
    import joblib
    import librosa
    import tensorflow_hub as hub

    store = Store(data_path("echobin.db"))
    print("Database:", store.path)
    try:
        bundle = joblib.load(args.model)
        model, classes = bundle["model4"], bundle["classes"]
        print("Classes:", classes)
        print("Loading YAMNet (first run downloads it)...")
        yamnet = hub.load("https://tfhub.dev/google/yamnet/1")
    except Exception as exc:
        services.report_error(store, "classifier", f"Model could not load: {exc}")
        raise
    services.heartbeat(store, "classifier", "ok",
                       f"{Path(args.model).name} + YAMNet loaded; classes {', '.join(classes)}")

    # These two functions must match the training notebook exactly.
    def features(clip):
        mfcc = librosa.feature.mfcc(y=clip, sr=SR, n_mfcc=20)
        return np.concatenate([
            mfcc.mean(axis=1), mfcc.std(axis=1),
            [librosa.feature.zero_crossing_rate(clip).mean(),
             librosa.feature.spectral_centroid(y=clip, sr=SR).mean(),
             np.abs(clip).max()]
        ])

    def yam_embed(clip):
        _, emb, _ = yamnet(clip.astype(np.float32))
        return emb.numpy().mean(axis=0)

    def predict(clip):
        x = np.concatenate([features(clip), yam_embed(clip)]).reshape(1, -1)
        probs = model.predict_proba(x)[0]
        if len(probs) != len(classes) or not np.all(np.isfinite(probs)):
            raise ValueError(f"the model returned unusable scores: {probs!r}")
        i = int(probs.argmax())
        return classes[i], float(probs[i]), probs

    def cut_clip(seg):
        env = librosa.feature.rms(y=seg, frame_length=512, hop_length=128)[0]
        s = int(env.argmax()) * 128 - int(0.1 * SR)
        s = max(0, min(s, len(seg) - SR))
        return seg[s:s + SR]

    rx = start_receiver(store)
    telemetry = TelemetryReceiver(store)
    telemetry.start()
    threading.Thread(target=service_loop, args=(store, args.dry_run), daemon=True).start()
    esp_ip = wait_for_esp(rx)
    if not args.dry_run:
        print("Ping ESP32:", send_cmd(esp_ip, "PING", wait_reply=True))
    thr = calibrate(rx)

    log_path = data_path(LOG_FILE)
    log_new = not Path(log_path).exists()
    log = open(log_path, "a", newline="")
    writer = csv.writer(log)
    if log_new:
        writer.writerow(["time", "predicted", "confidence", "sent_to_bin", "uid"])

    print("\nReady. Drop an item (Ctrl+C to stop).\n")
    buf = np.zeros(0, dtype=np.float32)
    trigger_at, cooldown_until = None, 0.0
    try:
        while True:
            blk = get_block(rx)
            if blk is None:
                continue
            buf = np.concatenate([buf, blk])

            if trigger_at is None:
                if len(buf) > 4 * SR:
                    buf = buf[-4 * SR:]
                if time.time() > cooldown_until and rms(blk) > thr:
                    trigger_at = len(buf) - len(blk)
            elif len(buf) - trigger_at >= int(1.3 * SR):
                seg = buf[max(0, trigger_at - int(0.2 * SR)): trigger_at + int(1.3 * SR)]
                clip = cut_clip(seg)
                uid = services.new_uid()
                try:
                    label, conf, probs = predict(clip)
                except Exception as exc:
                    # No made-up result: the item is not sorted and the error is visible on
                    # the System page. It stays on the boards for a second try.
                    services.report_error(store, "classifier",
                                          f"Inference failed ({type(exc).__name__}: {exc})", uid)
                    label = None
                if label is not None:
                    bin_name = label if conf >= CONF_MIN else "reject"
                    detail = "  ".join(f"{c}:{p:.2f}" for c, p in zip(classes, probs))
                    print(f"{time.strftime('%H:%M:%S')}  {label.upper():8s} ({conf:.0%})  "
                          f"-> bin: {bin_name}   [{detail}]   {uid}")
                    clip_ref = save_clip(args.save_clips, uid, clip) if args.save_clips else None
                    services.heartbeat(store, "classifier", "ok",
                                       f"Last inference: {label} at {conf:.0%}")
                    try:
                        services.record_detection(
                            store, label, conf, bin_name, source="hardware", uid=uid,
                            probs=dict(zip(classes, probs)), audio_ref=clip_ref,
                            captured_detail=f"Impact above {thr:.4f} RMS from {esp_ip}; "
                                            f"{rx.lost} packets lost so far")
                    except Exception as exc:
                        services.report_error(store, "database",
                                              f"Detection not stored ({exc})", uid)
                    writer.writerow([time.strftime("%Y-%m-%d %H:%M:%S"), label,
                                     f"{conf:.3f}", bin_name, uid])
                    log.flush()

                    if args.dry_run:
                        services.sort_sent(store, uid, False, "dry run: servos stay still",
                                           status="dry_run")
                    else:
                        try:
                            send_cmd(esp_ip, f"SORT {bin_name}")
                            services.sort_sent(store, uid, True,
                                               f"SORT {bin_name} sent to {esp_ip}:{CMD_PORT}")
                            services.heartbeat(store, "servo", "ok",
                                               f"SORT {bin_name} sent, waiting for SORTED")
                        except OSError as exc:
                            services.sort_sent(store, uid, False, f"UDP send failed: {exc}")
                            services.report_error(store, "servo", f"SORT not sent ({exc})", uid)

                # ignore the noise of the servos moving, then clear old audio
                t_end = time.time() + (0.5 if args.dry_run else SORT_COOLDOWN)
                while time.time() < t_end:
                    try:
                        rx.q.get(timeout=0.1)
                    except queue.Empty:
                        pass
                buf = np.zeros(0, dtype=np.float32)
                trigger_at = None
                cooldown_until = time.time() + 0.5
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        log.close()


# ---------------------------------------------------------------------- cmd
def cmd_cmd(args):
    rx = start_receiver()
    ip = wait_for_esp(rx)
    reply = send_cmd(ip, args.text, wait_reply=True, timeout=10.0)
    print("ESP32 replied:", reply)


# --------------------------------------------------------------------- main
def main():
    p = argparse.ArgumentParser(description="3Rhythm laptop side")
    sub = p.add_subparsers(dest="mode", required=True)

    sub.add_parser("monitor", help="show live sound level").set_defaults(func=cmd_monitor)

    r = sub.add_parser("record", help="record a WAV from the ESP32 mic")
    r.add_argument("--label", required=True, choices=["glass", "metal", "paper", "plastic"])
    r.add_argument("--item", required=True, help="item name, e.g. bottle1")
    r.add_argument("--raw-dir", default="raw")
    r.set_defaults(func=cmd_record)

    l = sub.add_parser("live", help="classify impacts and sort")
    l.add_argument("--model", default="model_v2.joblib")
    l.add_argument("--dry-run", action="store_true", help="classify only, do not move servos")
    l.add_argument("--save-clips", metavar="FOLDER", default=None,
                   help="save each classified 1-second clip as <detection id>.wav for the "
                        "verified dataset (personal recordings: never commit this folder)")
    l.set_defaults(func=cmd_live)

    c = sub.add_parser("cmd", help="send one command to the ESP32")
    c.add_argument("text", help='e.g. "SERVOS 90 90 90", "SORT glass", TEST, HOME, PING, LEVELS')
    c.set_defaults(func=cmd_cmd)

    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()

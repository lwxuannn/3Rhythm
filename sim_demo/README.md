# EchoBin sorting simulation (for the demo video)

**Everything in this folder is a simulation.** It does not talk to the ESP32 and does not change the production firmware, `echobin_host.py` or the dashboard code.

| Part of the real system | In this demo |
|---|---|
| INMP441 microphone on the ESP32 | Recorded WAV files in `samples/` |
| AI classifier on the laptop | **Real**: `model_v2.joblib` + YAMNet, same features as `echobin_host.py live` (or SCRIPTED mode, see below) |
| Two door servos and the chute servo | Animated on the page, with the firmware's angles and timings |
| Item falling into the bin | Animation only: no gravity, collisions, servo torque or jams |
| 5 × VL53L0X through the TCA9548A | Sliders on the page |
| Telegram alert at 80 % | On-page "simulated Telegram" pop-up; real Telegram only with `--telegram` |
| Streamlit admin dashboard | The real dashboard, reading `SIMULATED_DATA/` |

## 1. Add recorded sounds

Put WAV files in a folder named after what the item really is:

```
sim_demo/samples/glass/bottle_drop1.wav
sim_demo/samples/metal/can_drop1.wav
sim_demo/samples/paper/box_drop1.wav
sim_demo/samples/plastic/bottle_drop1.wav
sim_demo/samples/unlabeled/anything.wav     (no "recorded as" label)
```

Any length and sample rate works; the file is resampled to 16 kHz and the loudest 1-second impact is cut out, like the live script. One drop per file looks best. Clips from the training set (Google Drive `trash_sound/raw/` or the cut clips) are fine, but say in the video that these are recordings the model may have seen during training.

## 2. Run it

From the EchoBin folder, with the same Python packages as `echobin_host.py live`:

```bash
python -m pip install numpy librosa joblib tensorflow tensorflow-hub scikit-learn==1.6.1 "setuptools<81"
python sim_demo/sim_server.py --fresh
```

The browser opens http://127.0.0.1:8765. Pick a sample and press **Drop item**, or **Auto demo** to loop through all samples.

`setuptools<81` is needed because `tensorflow-hub` still imports `pkg_resources`. The first run downloads YAMNet from tfhub.dev, so the laptop needs internet.

Options:

| Flag | What it does |
|---|---|
| `--fresh` | Moves the old `SIMULATED_DATA/` aside (renamed, not deleted) and starts empty |
| `--scripted` | No AI. The label is the sample's folder name. The page shows a purple **SCRIPTED – NO AI** badge |
| `--telegram` | Also sends real Telegram alerts (needs `ECHOBIN_TELEGRAM_BOT_TOKEN` and `ECHOBIN_TELEGRAM_CHAT_ID`) |
| `--port 8765` | Change the port |
| `--wokwi` | Also send each result to the Wokwi sketch over public MQTT, so the Wokwi servos move too. See `simulation/wokwi_echobin_mqtt/README.md` |

If the model can't load (missing package, no internet for YAMNet), the server prints why and **falls back to SCRIPTED mode**. Check the badge on the page before recording: green **REAL MODEL ON LAPTOP** means the AI really ran.

## 3. Show the dashboard updating

In a second terminal, from the EchoBin folder:

```bash
# Windows:  set ECHOBIN_DATA_DIR=sim_demo\SIMULATED_DATA   and   set ECHOBIN_ADMIN_PASSWORD=...
export ECHOBIN_DATA_DIR=sim_demo/SIMULATED_DATA
export ECHOBIN_ADMIN_PASSWORD=choose-a-password
python -m streamlit run dashboard/app.py
```

Tick **Live mode** in the sidebar. Every drop and every slider change appears there within the refresh time. The sidebar shows the data folder `…/SIMULATED_DATA`.

## What the page does for one drop

It follows the firmware state machine in `esp32_echobin.ino`:

1. The item falls onto the closed boards and the impact sound plays.
2. The laptop classifies the WAV. Confidence under 40 % goes to **reject** (same `CONF_MIN` as the host script).
3. `MOVE_CHUTE`: the chute turns to the bin (glass 0°, metal 45°, plastic 90°, paper 135°, reject 180°) while the doors stay closed, 0.7 s.
4. `HOLD_DOORS_OPEN`: both doors open 45°, 3 s; the item falls through the chute into the bin.
5. `SETTLE_DOORS_CLOSED`: doors close, 0.5 s.
6. `WAIT_CHUTE_HOME`: chute returns to plastic (90°), 0.7 s.

The firmware turns the chute **before** opening the doors, so the item never falls into a moving chute. The page does the same.

## Pin labels

The labels come from one setting at the top of the script in `index.html` (`const PINS`). The default is the circuit you chose: **GPIO 15 top door, GPIO 16 middle door, GPIO 17 chute**.

Note: the production firmware `esp32_echobin.ino` and the main README currently say **15 = chute, 16 = left door, 17 = right door**. The page only shows labels, so this does not affect the demo, but the firmware and the circuit need to agree before the real rig is wired.

## Files

```
sim_server.py      local web server: classify WAVs, write SIMULATED_DATA CSVs
sim_classifier.py  copy of the feature code in echobin_host.py live (keep in sync)
index.html         the animation page
samples/           your WAV files, one folder per material
SIMULATED_DATA/    detections.csv, bin_levels.csv, echobin.db (made when it runs)
```

Simulated level rows use pretend distances (300 mm empty, 50 mm full) because the CSV format needs a distance.

## Teach the AI your own drops (added 2026-12-11)

The original model (`model_v2.joblib`) was trained on phone recordings, so drops
heard by the laptop microphone often come out as paper or plastic. The panel
**"Teach the AI your drops"** lets you fix that yourself:

1. Tap a material (glass, metal, paper, plastic).
2. Tap **Record** and drop an item of that material on the acrylic board. With
   "Keep recording" ticked it listens again after each drop; tap **Stop** when done.
   Aim for about 15 drops per material, using several different items.
   **Undo last** moves a bad recording to `training_live/_removed/`.
3. Tap **Retrain model**. A new model is built from the recorded WAVs in
   `samples/` (split into single drops, like the training notebook) plus your
   drops, with the same features and model type as model_v2.
4. The page shows accuracy **before → after**, measured only on drops that the
   model being tested did not train on (5-fold cross-validation over your drops).
   If you dropped the same items many times, this is accuracy on those items:
   also try items you did not record.

New models are saved as `models/model_custom_<time>.joblib`; `model_v2.joblib` is
never changed. Pick any model in **Model in use**; the choice is remembered in
`models/active_model.txt` (delete that file to go back to model_v2 on restart).
Your labelled drops are in `training_live/<material>/`.

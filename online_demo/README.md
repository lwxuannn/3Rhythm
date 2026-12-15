# 3Rhythm Simulator (online demo)

**Everything on this page is a simulation.** No ESP32 or real bin is connected.

- **Real:** the sound classifier (model_v2 family + YAMNet) really classifies each recorded WAV on the server.
  YAMNet runs as TensorFlow Lite (`yamnet/yamnet_embed_1s.tflite`, same weights as tfhub.dev YAMNet) so it fits a free host.
  Every deploy runs `sim_demo/check_samples.py` and fails if any sample WAV would go to the wrong bin.
- **Simulated:** the item drop, both acrylic doors and the chute servo (animation with the firmware's angles and timings),
  the five bin-fill sensors (sliders) and the 80 % full alert (on-page pop-up; a real Telegram message too when
  `ECHOBIN_TELEGRAM_BOT_TOKEN` and `ECHOBIN_TELEGRAM_CHAT_ID` are set in Render's Environment settings, see TELEGRAM_SETUP.md).
- Live mic uses the visitor's microphone (not the INMP441), so it can be less accurate. Recordings are deleted after classification.
- The "Teach the AI" panel is off online so one visitor can't change the model for everybody.

Deployed on Render with `render.yaml` at the top of the repository (branch `main`, folder `online_demo/`). Render redeploys by itself on every push to main.
To update it: change the code in `sim_demo/`, run `python sim_demo/deploy/sync_online_demo.py`, then commit and push to main
(free plan: sleeps after 15 minutes without visitors; the first visit after that takes about a minute).

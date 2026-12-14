---
title: EchoBin Sorting Simulation
emoji: ♻️
colorFrom: green
colorTo: blue
sdk: docker
app_port: 7860
pinned: false
---

# EchoBin sorting simulation (online demo)

**Everything on this page is a simulation.** No ESP32 or real bin is connected.

- **Real:** the sound classifier (`model_v2` family + YAMNet) really classifies each recorded WAV on this server.
- **Simulated:** the item drop, both acrylic doors and the chute servo (animation with the firmware's angles and timings), the five bin-fill sensors (sliders) and the 80 % full alert (on-page pop-up, no real Telegram message).
- Live mic uses *your* microphone, which is not the INMP441 the model was trained with, so it can be less accurate. Recordings are classified and then deleted.
- The "Teach the AI" panel is off here so one visitor can't change the model for everybody.

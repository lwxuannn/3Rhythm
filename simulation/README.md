# EchoBin simulation (Wokwi)

**Simulation only.** Nothing here replaces `esp32_echobin/esp32_echobin.ino`,
`echobin_host.py` or the dashboard. Everything printed by these sketches is
tagged `[SIM]`.

Servo pins used here (your current circuit):

| GPIO | Servo |
|---|---|
| 15 | Top door |
| 16 | Middle door |
| 17 | Bottom swing chute |

> The production firmware still uses 15 = chute, 16 = left door, 17 = right door.
> Check the real rig's wiring before flashing it. That fix is separate.

## Step 1: servo smoke test (`wokwi_servo_smoke_test/`)

1. On wokwi.com, start a new **ESP32-S3** Arduino project.
2. Replace the project's `sketch.ino` and `diagram.json` with the files from
   this folder. No library is needed any more (see "Why the servos did not move").
3. Press Play. Each servo moves on its own, 90 -> 0 -> 180 -> 90, with long
   pauses: first the blue-horn top door (15), then the green middle door (16),
   then the red-horn chute (17).
4. Serial should say `attach ... OK` three times. If one says `FAILED`, or a horn
   never moves, check that its wire goes to the servo's **PWM** pin.

Servo V+ is wired to the ESP32 5V pin **only inside the simulator**. On the real
rig, the three MG996R servos must use the separate 5 V supply with a common ground.

## Step 2: EchoBin simulation (`wokwi_echobin_sim/`)

Copy the three files into a new ESP32-S3 Wokwi project the same way and press Play.
At boot each servo wiggles once so you can match the icons to their pins.

**Inputs**

- Five slide potentiometers (glass, metal, plastic, paper, reject) stand in for
  the VL53L0X sensors. Slide one above 80% and Serial prints
  `FULL ALERT` and the red **BIN FULL** LED turns on. The alert re-arms below 75%.
- Type commands in the Serial Monitor:

| Command | What happens |
|---|---|
| `CLASSIFY glass 0.78` | Applies the real 40% rule, then sorts (confidence under 0.40 goes to reject) |
| `SORT paper` | Sorts straight to a bin |
| `DEMO` | Four scripted drops, labelled SCRIPTED |
| `TEST` | Visits every bin once |
| `HOME`, `LEVELS`, `HELP` | |

**Sort sequence** (same timing as production): chute moves (0.7 s), both doors
open 45 degrees (3 s), doors close (0.5 s), chute returns to plastic (90 degrees).

Chute angles: glass 0, metal 45, plastic 90, paper 135, reject 180.

## Why the servos did not move (fixed 2026-12-11)

Tested on wokwi.com (ESP32-S3, Arduino core 3.3.12). With the ESP32Servo
library, Serial printed `attach ... OK` and every angle, but the servo icons
never moved (their angle stayed at 0 the whole run). Driving the same pins with
the core's own LEDC PWM made all three move. Both sketches now contain a small
`Servo` class built on LEDC instead of `#include <ESP32Servo.h>`, so
`libraries.txt` is no longer needed (leaving it in is harmless).

Wokwi's servo maps 544-2400 us to 0-180 deg, so the sketches attach with
544/2400. Verified: each servo reaches 0, 90 and 180 in the smoke test, and
`CLASSIFY glass 0.78` drives chute 0 -> doors 45/135 -> close -> chute 90.

This is a simulator finding only. It does not say anything about ESP32Servo on
the real board, and the production firmware is unchanged.

## What this does not simulate

- No microphone: Wokwi cannot simulate the INMP441 I2S mic. The AI result is
  typed in or scripted. The plan is a laptop script that classifies recorded WAV
  files with `model_v2.joblib` and prints the `CLASSIFY` line to paste here.
- No ToF sensors or multiplexer: potentiometers set the levels.
- No Wi-Fi, UDP or Telegram.
- No physics: the servo icons show the commanded angle only. There is no gravity,
  no item, no torque and no jams.

Both sketches compiled and ran on wokwi.com on 2026-12-11.

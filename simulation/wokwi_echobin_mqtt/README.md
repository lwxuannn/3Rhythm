# Wokwi + browser demo bridge (SIMULATION ONLY)

Each drop in the laptop browser demo sends its result to this Wokwi sketch, so the Wokwi servos move by themselves. You don't type `CLASSIFY` any more.

```
laptop: sim_demo/sim_server.py --wokwi
   │  classifies the WAV, then publishes "CLASSIFY glass 0.78"
   ▼
public MQTT broker  broker.hivemq.com:1883   topic echobin/sim-19ec5b/cmd
   ▲
   │  subscribes over Wokwi-GUEST Wi-Fi
Wokwi ESP32-S3 (this sketch): 40% reject rule → chute → doors open 3 s → close → chute home
```

**Why a public MQTT broker:** the simulated ESP32 on wokwi.com can reach the internet through Wokwi-GUEST, but it can't reach `localhost` on your laptop. Both sides can reach a public broker, and it needs no account and no extra software. The Wokwi Private IoT Gateway can reach your laptop too, but it needs an extra program on the laptop and only works in the VS Code extension or a paid plan, so it's more setup for a beginner.

## Steps

1. On wokwi.com, start a new **ESP32-S3** Arduino project. Replace `sketch.ino`, `diagram.json` and `libraries.txt` with the files in this folder (`libraries.txt` adds **PubSubClient**).
2. Press Play. Wait until Serial shows `[SIM][MQTT] connected, listening on echobin/sim-19ec5b/cmd`.
3. On the laptop, from the EchoBin folder, run:
   ```bash
   python sim_demo/sim_server.py --wokwi
   ```
   It prints `MQTT broker reachable.`
4. In the browser demo, press **Drop item**. The page log says `Sent to Wokwi over MQTT: CLASSIFY …`. Wokwi Serial shows `[SIM][MQTT] received: …`, and the three servos run the sort.

For the video, put the browser and the Wokwi tab side by side. Wokwi starts about half a second after the browser.

## If something doesn't work

- **Wokwi keeps printing `connecting ...` / `connected` again:** keep the Wokwi tab visible. A background tab makes the simulation run slower than real time, and the broker can drop the link. The sketch uses a 60 s keep-alive to make this rarer.
- **Wokwi says `failed (state -2)`:** the broker was busy or unreachable. The sketch retries every 3 seconds.
- **Laptop says the broker is not reachable:** some school or office networks block port 1883. Try a phone hotspot.
- **Servos don't move but `received` shows up:** check that the line says `CLASSIFY` and that the sorter isn't busy. A drop that arrives during a sort is queued and runs next.
- **The laptop and Wokwi topics must match.** If you change `MQTT_TOPIC` in `sketch.ino`, start the server with `--topic <same topic>`.
- **The broker is public.** Anyone who knows the topic could read the sort commands or send fake ones. Only simulated commands go over it.

Serial Monitor commands (`CLASSIFY`, `SORT`, `DEMO`, `TEST`, `HOME`, `LEVELS`) still work. Bin levels in Wokwi come from its five slide potentiometers. The browser sliders are separate, so show only one set of levels in the video.

This sketch is a copy of `../wokwi_echobin_sim/` with the MQTT part added. It keeps the LEDC servo driver, because ESP32Servo doesn't move servos on Wokwi's ESP32-S3.

Tested on wokwi.com on 2026-12-11: compiles with PubSubClient, connects to the broker, and a published `CLASSIFY metal 0.66` / `CLASSIFY paper 0.52` ran the full sort (chute 45 / 135, doors 45 and 135, close, chute back to 90).

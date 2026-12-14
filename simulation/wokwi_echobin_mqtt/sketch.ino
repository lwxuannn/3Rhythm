/*
 * EchoBin Wokwi simulation + MQTT bridge  (SIMULATION ONLY - does not replace esp32_echobin.ino)
 *
 * Same as wokwi_echobin_sim/sketch.ino, plus: the simulated ESP32 joins
 * Wokwi-GUEST Wi-Fi and listens on a public MQTT broker. Each drop in the
 * laptop browser demo (python sim_demo/sim_server.py --wokwi) publishes
 * "CLASSIFY <label> <confidence>" there, and the servos here move on their own.
 * Serial Monitor commands still work too.
 *
 * MQTT_TOPIC must match MQTT_TOPIC in sim_demo/sim_server.py. The broker is
 * public: anyone who knows the topic can read or send to it. Only simulated
 * sort commands travel over it.
 *
 * What is real here: the sort sequence logic (chute -> doors open 3 s ->
 * doors close -> chute home to plastic), the 40% reject rule and the 80% full
 * alert with re-arm at 75%, copied from the production firmware and host.
 *
 * What is SIMULATED:
 *   - No microphone. Wokwi cannot simulate the INMP441 I2S mic. The AI result
 *     is typed in (CLASSIFY <label> <confidence>), taken from the laptop WAV
 *     replay script, or scripted by DEMO.
 *   - No VL53L0X / TCA9548A. Five potentiometers stand in for the bin-level
 *     sensors; turn a knob to set that bin's fill percentage.
 *   - No UDP audio stream. Results arrive over MQTT (or the Serial Monitor).
 *   - No physics: the servo icons only show the commanded angle.
 *
 * Pin mapping (Lissa's current circuit):
 *   GPIO 15 = TOP door servo, GPIO 16 = MIDDLE door servo,
 *   GPIO 17 = BOTTOM swing-chute servo.
 *   Level pots: glass GPIO 1, metal GPIO 2, plastic GPIO 3, paper GPIO 7,
 *   reject GPIO 10 (ADC1 pins, clear of mic 4-6 and I2C 8-9).
 *   Full-bin alert LED: GPIO 21.
 *
 * Serial Monitor commands (type, then Enter):
 *   CLASSIFY <glass|metal|plastic|paper> <confidence 0..1>   e.g. CLASSIFY glass 0.78
 *   SORT <glass|metal|plastic|paper|reject>
 *   DEMO      run a scripted sequence of four drops (labelled SCRIPTED)
 *   TEST      visit every bin once
 *   HOME      doors closed, chute to plastic
 *   LEVELS    print all bin levels now
 *   HELP
 */
// ---------------------------------------------------------------------------
// SimServo: tiny servo driver on raw LEDC PWM (SIMULATION ONLY).
// Why: in Wokwi's ESP32-S3 (Arduino core 3.3.x) the ESP32Servo library reports
// "attach OK" but the servo icons never move. Driving LEDC directly works.
// Wokwi's servo maps 544-2400 us to 0-180 deg, so attach() uses that range here.
// The production firmware keeps its own servo code; this class is not for the rig.
// ---------------------------------------------------------------------------
class Servo {
 public:
  void setPeriodHertz(int hz) { hz_ = hz; }
  bool attach(uint8_t pin, int minUs = 544, int maxUs = 2400) {
    pin_ = pin; minUs_ = minUs; maxUs_ = maxUs;
#if ESP_ARDUINO_VERSION_MAJOR >= 3
    ok_ = ledcAttach(pin_, hz_, kBits);
#else
    static uint8_t nextChannel = 0;
    ch_ = nextChannel++;
    ok_ = ledcSetup(ch_, hz_, kBits) > 0;
    ledcAttachPin(pin_, ch_);
#endif
    return ok_;
  }
  bool attached() const { return ok_; }
  void write(int angle) {
    if (!ok_) return;
    angle = constrain(angle, 0, 180);
    uint32_t us = minUs_ + (uint32_t)angle * (maxUs_ - minUs_) / 180;
    uint32_t duty = us * ((1UL << kBits) - 1) / (1000000UL / hz_);
#if ESP_ARDUINO_VERSION_MAJOR >= 3
    ledcWrite(pin_, duty);
#else
    ledcWrite(ch_, duty);
#endif
  }
 private:
  static constexpr uint8_t kBits = 14;
  uint8_t pin_ = 0, ch_ = 0;
  int hz_ = 50, minUs_ = 544, maxUs_ = 2400;
  bool ok_ = false;
};

#include <WiFi.h>
#include <PubSubClient.h>

// ---------------------------- MQTT bridge ----------------------------------
static const char *WIFI_SSID = "Wokwi-GUEST";   // Wokwi's simulated internet access
static const char *MQTT_HOST = "broker.hivemq.com";
static constexpr uint16_t MQTT_PORT = 1883;
static const char *MQTT_TOPIC = "echobin/sim-19ec5b/cmd";   // same as sim_server.py

WiFiClient wifiClient;
PubSubClient mqtt(wifiClient);
uint32_t lastMqttTry = 0;
String pendingCmd;          // one command waits here if a drop arrives while sorting

// ------------------------------- Pins --------------------------------------
static constexpr uint8_t PIN_SERVO_TOP_DOOR = 15;
static constexpr uint8_t PIN_SERVO_MIDDLE_DOOR = 16;
static constexpr uint8_t PIN_SERVO_CHUTE = 17;
static constexpr uint8_t PIN_ALERT_LED = 21;

// ---------------------------- Servo angles ---------------------------------
static constexpr int CHUTE_GLASS_DEG = 0;
static constexpr int CHUTE_METAL_DEG = 45;
static constexpr int CHUTE_PLASTIC_DEG = 90;
static constexpr int CHUTE_PAPER_DEG = 135;
static constexpr int CHUTE_REJECT_DEG = 180;

static constexpr int DOOR_CLOSED_DEG = 90;
static constexpr int DOOR_OPEN_OFFSET_DEG = 45;  // top opens to 45, middle to 135

static constexpr uint32_t CHUTE_SETTLE_MS = 700;
static constexpr uint32_t ITEM_DROP_HOLD_MS = 3000;
static constexpr uint32_t DOOR_CLOSE_SETTLE_MS = 500;
static constexpr uint32_t CHUTE_HOME_SETTLE_MS = 700;

static constexpr float CONF_MIN = 0.40f;  // same as echobin_host.py
static constexpr int FULL_ALERT_PERCENT = 80;
static constexpr int FULL_ALERT_RESET_PERCENT = 75;
static constexpr uint32_t LEVEL_REPORT_MS = 5000;

struct Bin {
  const char *name;
  uint8_t potPin;
  int chuteAngle;
};

static constexpr Bin BINS[] = {
  {"glass",   1,  CHUTE_GLASS_DEG},
  {"metal",   2,  CHUTE_METAL_DEG},
  {"plastic", 3,  CHUTE_PLASTIC_DEG},
  {"paper",   7,  CHUTE_PAPER_DEG},
  {"reject",  10, CHUTE_REJECT_DEG}
};
static constexpr size_t BIN_COUNT = sizeof(BINS) / sizeof(BINS[0]);

int levelPct[BIN_COUNT] = {};
bool fullAlertSent[BIN_COUNT] = {};

Servo topDoor;
Servo middleDoor;
Servo chute;

enum SortState : uint8_t { IDLE, MOVE_CHUTE, HOLD_DOORS_OPEN, SETTLE_DOORS_CLOSED, WAIT_CHUTE_HOME };
SortState sortState = IDLE;
uint32_t stateAt = 0;
int activeBin = -1;
bool testMode = false;

// Scripted demo: label, confidence. Clearly not live audio.
struct DemoDrop { const char *label; float conf; };
static constexpr DemoDrop DEMO_DROPS[] = {
  {"glass", 0.78f}, {"metal", 0.66f}, {"paper", 0.52f}, {"plastic", 0.31f}
};
static constexpr size_t DEMO_COUNT = sizeof(DEMO_DROPS) / sizeof(DEMO_DROPS[0]);
int demoIndex = -1;
uint32_t demoNextAt = 0;

uint32_t lastLevelReport = 0;
String inputLine;

// ------------------------------ Helpers ------------------------------------
int findBin(String name) {
  name.trim();
  for (size_t i = 0; i < BIN_COUNT; ++i) {
    if (name.equalsIgnoreCase(BINS[i].name)) return (int)i;
  }
  return -1;
}

void doorsClosed() {
  topDoor.write(DOOR_CLOSED_DEG);
  middleDoor.write(DOOR_CLOSED_DEG);
}

void doorsOpen() {
  topDoor.write(DOOR_CLOSED_DEG - DOOR_OPEN_OFFSET_DEG);
  middleDoor.write(DOOR_CLOSED_DEG + DOOR_OPEN_OFFSET_DEG);
}

bool startSort(int index) {
  if (index < 0 || index >= (int)BIN_COUNT) {
    Serial.println("[SIM] ERR unknown bin");
    return false;
  }
  if (sortState != IDLE) {
    Serial.println("[SIM] ERR sorter busy");
    return false;
  }
  activeBin = index;
  chute.write(BINS[index].chuteAngle);
  sortState = MOVE_CHUTE;
  stateAt = millis();
  Serial.printf("[SIM] SORT %s: chute -> %d deg (GPIO %u); doors stay closed\n",
                BINS[index].name, BINS[index].chuteAngle, PIN_SERVO_CHUTE);
  return true;
}

// Same rule as echobin_host.py live: below 40% confidence -> reject bin.
void classifyAndSort(const String &label, float conf, bool scripted) {
  const int labelBin = findBin(label);
  if (labelBin < 0 || labelBin == 4) {
    Serial.println("[SIM] ERR label must be glass, metal, plastic or paper");
    return;
  }
  const char *bin = conf >= CONF_MIN ? BINS[labelBin].name : "reject";
  Serial.printf("[SIM] DETECT%s: %s (%.0f%%) -> bin: %s%s\n",
                scripted ? " (SCRIPTED)" : "", BINS[labelBin].name, conf * 100.0f, bin,
                conf >= CONF_MIN ? "" : "  [confidence below 40%]");
  startSort(findBin(bin));
}

void finishSort() {
  const int done = activeBin;
  if (testMode && done + 1 < (int)BIN_COUNT) {
    activeBin = -1;
    sortState = IDLE;
    startSort(done + 1);
    return;
  }
  Serial.printf("[SIM] SORTED %s; doors closed, chute home at plastic\n", BINS[done].name);
  testMode = false;
  activeBin = -1;
  sortState = IDLE;
}

void serviceSort() {
  if (sortState == IDLE) return;
  const uint32_t elapsed = millis() - stateAt;
  switch (sortState) {
    case MOVE_CHUTE:
      if (elapsed >= CHUTE_SETTLE_MS) {
        doorsOpen();
        Serial.printf("[SIM] Doors OPEN (top GPIO %u -> %d, middle GPIO %u -> %d); item drops\n",
                      PIN_SERVO_TOP_DOOR, DOOR_CLOSED_DEG - DOOR_OPEN_OFFSET_DEG,
                      PIN_SERVO_MIDDLE_DOOR, DOOR_CLOSED_DEG + DOOR_OPEN_OFFSET_DEG);
        sortState = HOLD_DOORS_OPEN;
        stateAt = millis();
      }
      break;
    case HOLD_DOORS_OPEN:
      if (elapsed >= ITEM_DROP_HOLD_MS) {
        doorsClosed();
        Serial.println("[SIM] Doors CLOSING");
        sortState = SETTLE_DOORS_CLOSED;
        stateAt = millis();
      }
      break;
    case SETTLE_DOORS_CLOSED:
      if (elapsed >= DOOR_CLOSE_SETTLE_MS) {
        chute.write(CHUTE_PLASTIC_DEG);
        Serial.println("[SIM] Chute returning to plastic (90 deg)");
        sortState = WAIT_CHUTE_HOME;
        stateAt = millis();
      }
      break;
    case WAIT_CHUTE_HOME:
      if (elapsed >= CHUTE_HOME_SETTLE_MS) finishSort();
      break;
    default:
      break;
  }
}

// --------------------------- Simulated levels ------------------------------
void readLevels() {
  bool anyFull = false;
  for (size_t i = 0; i < BIN_COUNT; ++i) {
    const int raw = analogRead(BINS[i].potPin);  // 0..4095
    levelPct[i] = constrain((int)lroundf(raw * 100.0f / 4095.0f), 0, 100);

    if (levelPct[i] >= FULL_ALERT_PERCENT && !fullAlertSent[i]) {
      fullAlertSent[i] = true;
      Serial.printf("[SIM] FULL ALERT: %s bin is %d%% full (simulated level)\n",
                    BINS[i].name, levelPct[i]);
    } else if (levelPct[i] <= FULL_ALERT_RESET_PERCENT) {
      fullAlertSent[i] = false;
    }
    anyFull |= levelPct[i] >= FULL_ALERT_PERCENT;
  }
  digitalWrite(PIN_ALERT_LED, anyFull ? HIGH : LOW);
}

void printLevels() {
  Serial.print("[SIM] LEVELS (simulated):");
  for (size_t i = 0; i < BIN_COUNT; ++i) {
    Serial.printf(" %s=%d%%", BINS[i].name, levelPct[i]);
  }
  Serial.println();
}

// ------------------------------ Commands -----------------------------------
void printHelp() {
  Serial.println("Commands:");
  Serial.println("  CLASSIFY <glass|metal|plastic|paper> <0..1>   e.g. CLASSIFY glass 0.78");
  Serial.println("  SORT <glass|metal|plastic|paper|reject>");
  Serial.println("  DEMO | TEST | HOME | LEVELS | HELP");
}

void handleCommand(String cmd) {
  cmd.trim();
  if (cmd.length() == 0) return;
  String upper = cmd;
  upper.toUpperCase();

  if (upper.startsWith("CLASSIFY ")) {
    String rest = cmd.substring(9);
    rest.trim();
    const int sp = rest.indexOf(' ');
    if (sp < 0) {
      Serial.println("[SIM] ERR usage: CLASSIFY <label> <confidence>");
      return;
    }
    float conf = rest.substring(sp + 1).toFloat();
    if (conf > 1.0f) conf /= 100.0f;  // accept 78 as well as 0.78
    // the laptop adds SCRIPTED when no AI model ran
    classifyAndSort(rest.substring(0, sp), constrain(conf, 0.0f, 1.0f), upper.endsWith(" SCRIPTED"));
  } else if (upper == "PING") {
    Serial.println("[SIM] PING from laptop over MQTT");
  } else if (upper.startsWith("SORT ")) {
    startSort(findBin(cmd.substring(5)));
  } else if (upper == "DEMO") {
    if (sortState != IDLE || demoIndex >= 0) Serial.println("[SIM] ERR sorter busy");
    else {
      Serial.println("[SIM] DEMO: scripted drops, not live audio");
      demoIndex = 0;
      demoNextAt = millis();
    }
  } else if (upper == "TEST") {
    if (sortState != IDLE) Serial.println("[SIM] ERR sorter busy");
    else {
      testMode = true;
      startSort(0);
    }
  } else if (upper == "HOME") {
    if (sortState != IDLE) Serial.println("[SIM] ERR sorter busy");
    else {
      doorsClosed();
      chute.write(CHUTE_PLASTIC_DEG);
      Serial.println("[SIM] HOME: doors closed, chute at plastic");
    }
  } else if (upper == "LEVELS") {
    printLevels();
  } else if (upper == "HELP" || upper == "?") {
    printHelp();
  } else {
    Serial.println("[SIM] ERR unknown command (type HELP)");
  }
}

void serviceSerial() {
  while (Serial.available() > 0) {
    const char c = (char)Serial.read();
    if (c == '\n' || c == '\r') {
      handleCommand(inputLine);
      inputLine = "";
    } else if (inputLine.length() < 80) {
      inputLine += c;
    }
  }
}

// ------------------------------ MQTT ---------------------------------------
void onMqttMessage(char *topic, byte *payload, unsigned int length) {
  String msg;
  for (unsigned int i = 0; i < length && i < 80; ++i) msg += (char)payload[i];
  msg.trim();
  Serial.printf("[SIM][MQTT] received: %s\n", msg.c_str());
  if (sortState != IDLE || demoIndex >= 0) {
    pendingCmd = msg;   // run it when the current sort finishes
    Serial.println("[SIM][MQTT] sorter busy, queued");
    return;
  }
  handleCommand(msg);
}

void serviceMqtt() {
  if (WiFi.status() != WL_CONNECTED) return;
  if (!mqtt.connected()) {
    if (millis() - lastMqttTry < 3000) return;
    lastMqttTry = millis();
    String id = "echobin-wokwi-" + String((uint32_t)esp_random(), HEX);
    Serial.printf("[SIM][MQTT] connecting to %s ...\n", MQTT_HOST);
    if (mqtt.connect(id.c_str())) {
      mqtt.subscribe(MQTT_TOPIC);
      Serial.printf("[SIM][MQTT] connected, listening on %s\n", MQTT_TOPIC);
    } else {
      Serial.printf("[SIM][MQTT] failed (state %d), retrying\n", mqtt.state());
    }
    return;
  }
  mqtt.loop();
  if (pendingCmd.length() && sortState == IDLE && demoIndex < 0) {
    String cmd = pendingCmd;
    pendingCmd = "";
    handleCommand(cmd);
  }
}

void serviceDemo() {
  if (demoIndex < 0 || sortState != IDLE || millis() < demoNextAt) return;
  if (demoIndex >= (int)DEMO_COUNT) {
    Serial.println("[SIM] DEMO finished");
    demoIndex = -1;
    return;
  }
  classifyAndSort(DEMO_DROPS[demoIndex].label, DEMO_DROPS[demoIndex].conf, true);
  ++demoIndex;
  demoNextAt = millis() + 1500;  // pause between drops once the sorter is idle
}

// ------------------------------- Setup -------------------------------------
void identifyServo(Servo &s, const char *name, uint8_t pin) {
  // A visible wiggle at boot, so each icon can be matched to its pin.
  Serial.printf("[SIM] identify %s on GPIO %u\n", name, pin);
  s.write(60);
  delay(400);
  s.write(120);
  delay(400);
  s.write(90);
  delay(400);
}

void setup() {
  Serial.begin(115200);
  delay(300);
  Serial.println("\n[SIM] EchoBin Wokwi simulation - SIMULATED DATA, not the real rig");

  pinMode(PIN_ALERT_LED, OUTPUT);
  analogReadResolution(12);

  topDoor.setPeriodHertz(50);
  middleDoor.setPeriodHertz(50);
  chute.setPeriodHertz(50);
  topDoor.attach(PIN_SERVO_TOP_DOOR, 544, 2400);
  middleDoor.attach(PIN_SERVO_MIDDLE_DOOR, 544, 2400);
  chute.attach(PIN_SERVO_CHUTE, 544, 2400);
  Serial.printf("[SIM] attach top door GPIO %u: %s\n", PIN_SERVO_TOP_DOOR, topDoor.attached() ? "OK" : "FAILED");
  Serial.printf("[SIM] attach middle door GPIO %u: %s\n", PIN_SERVO_MIDDLE_DOOR, middleDoor.attached() ? "OK" : "FAILED");
  Serial.printf("[SIM] attach chute GPIO %u: %s\n", PIN_SERVO_CHUTE, chute.attached() ? "OK" : "FAILED");

  identifyServo(topDoor, "TOP door", PIN_SERVO_TOP_DOOR);
  identifyServo(middleDoor, "MIDDLE door", PIN_SERVO_MIDDLE_DOOR);
  identifyServo(chute, "BOTTOM chute", PIN_SERVO_CHUTE);
  doorsClosed();
  chute.write(CHUTE_PLASTIC_DEG);

  readLevels();
  printLevels();
  printHelp();

  Serial.print("[SIM] Wi-Fi: connecting to Wokwi-GUEST");
  WiFi.begin(WIFI_SSID, "", 6);   // channel 6 makes Wokwi connect faster
  for (int i = 0; i < 40 && WiFi.status() != WL_CONNECTED; ++i) {
    delay(250);
    Serial.print(".");
  }
  Serial.println(WiFi.status() == WL_CONNECTED ? " connected" : " not yet (will keep trying)");
  mqtt.setServer(MQTT_HOST, MQTT_PORT);
  // Wokwi can run slower than real time (e.g. when its tab is in the background).
  // A longer keep-alive stops the broker from dropping the link between pings.
  mqtt.setKeepAlive(60);
  mqtt.setCallback(onMqttMessage);
}

void loop() {
  serviceSerial();
  serviceMqtt();
  serviceSort();
  serviceDemo();

  const uint32_t now = millis();
  if (now - lastLevelReport >= LEVEL_REPORT_MS && sortState == IDLE) {
    lastLevelReport = now;
    readLevels();
    printLevels();
  }
  delay(5);
}

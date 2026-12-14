/*
 * 3Rhythm Wokwi servo smoke test  (SIMULATION ONLY - not production firmware)
 *
 * Moves ONE servo at a time with large, easy-to-see moves (90 -> 0 -> 180 -> 90)
 * so you can tell which servo icon is wired to which GPIO.
 *
 * Pin mapping (Lissa's current circuit):
 *   GPIO 15 = TOP door servo
 *   GPIO 16 = MIDDLE door servo
 *   GPIO 17 = BOTTOM swing-chute servo
 *
 * In diagram.json each servo's "PWM" pin must be wired to the matching
 * ESP32 pin, e.g. [ "esp:17", "chute:PWM", ... ]. A wire to V+ or GND will
 * look connected but the horn will never move.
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

Servo servoObjs[3];
const char *SERVO_NAMES[3] = {"TOP door", "MIDDLE door", "BOTTOM chute"};
const uint8_t SERVO_PINS[3] = {15, 16, 17};
constexpr size_t SERVO_COUNT = 3;

void moveAndReport(size_t i, int angle) {
  servoObjs[i].write(angle);
  Serial.printf("  %-13s GPIO %u -> %3d deg\n", SERVO_NAMES[i], SERVO_PINS[i], angle);
  delay(1200);  // long pause so the move is easy to see in the simulator
}

void setup() {
  Serial.begin(115200);
  delay(300);
  Serial.println("\n[SIM] 3Rhythm Wokwi servo smoke test");

  for (size_t i = 0; i < SERVO_COUNT; ++i) {
    servoObjs[i].setPeriodHertz(50);
    servoObjs[i].attach(SERVO_PINS[i], 544, 2400);
    Serial.printf("attach %-13s GPIO %u: %s\n", SERVO_NAMES[i], SERVO_PINS[i],
                  servoObjs[i].attached() ? "OK" : "FAILED");
  }
  Serial.println("Watch one servo at a time. If a horn never moves, check its PWM wire.");
}

void loop() {
  for (size_t i = 0; i < SERVO_COUNT; ++i) {
    Serial.printf("\nNow moving: %s (GPIO %u)\n", SERVO_NAMES[i], SERVO_PINS[i]);
    moveAndReport(i, 90);
    moveAndReport(i, 0);
    moveAndReport(i, 180);
    moveAndReport(i, 90);
  }
  Serial.println("\nCycle done. Repeating in 2 s.");
  delay(2000);
}

// main.cpp — Thin orchestration: wire NetworkManager, ArtNetReceiver and
//             LEDController together in setup() / loop().
#include <Arduino.h>
#include <QNEthernet.h>
#include "Config.h"
#include "NetworkManager.h"
#include "ArtNetReceiver.h"
#include "LEDController.h"

// Components
NetworkManager network;
ArtNetReceiver receiver;
LEDController  ledController;

// Activity LED state
unsigned long activityLEDLastOn = 0;

// Track whether the receiver was previously listening so we can
// react to network state transitions.
bool wasListening = false;

void setup() {
  // Status LEDs
  pinMode(Config::POWER_LED_PIN, OUTPUT);
  pinMode(Config::ACTIVITY_LED_PIN, OUTPUT);
  digitalWrite(Config::POWER_LED_PIN, HIGH);

  // Serial
  Serial.begin(115200);
  while (!Serial && millis() < 5000) {}

  // LED strips
  ledController.begin();

  // Ethernet (DHCP, link callbacks)
  Serial.println("Starting Ethernet with QNEthernet...");
  network.begin();

  // Start the Art-Net receiver immediately if the network is already up
  if (network.isReady()) {
    receiver.begin();
  }

  Serial.println("Setup complete, entering main loop.");
}

void loop() {
  unsigned long now = millis();

  // Keep the network stack ticking (ensures link/DHCP callbacks fire
  // even when the receiver is not yet listening).
  qindesign::network::Ethernet.loop();

  // Activity LED timeout
  if (now - activityLEDLastOn >= Config::ACTIVITY_LED_ON_MS) {
    digitalWrite(Config::ACTIVITY_LED_PIN, LOW);
  }

  // Start / stop receiver in response to network state changes
  bool ready = network.isReady();
  if (ready && !wasListening) {
    receiver.begin();
  } else if (!ready && wasListening) {
    receiver.stop();
  }
  wasListening = receiver.isListening();

  if (!receiver.isListening()) return;

  // ---- Drain all pending packets into universe slots ----
  int dmxCount = receiver.drainQueue();

  // Pulse activity LED when new data arrives
  if (dmxCount > 0 &&
      (now - activityLEDLastOn >= Config::ACTIVITY_LED_TOTAL_MS)) {
    digitalWrite(Config::ACTIVITY_LED_PIN, HIGH);
    activityLEDLastOn = now;
  }

  // ---- Apply dirty universe slots to pixels and show ----
  ledController.update(receiver.slots(), now,
                       receiver.syncMode(),
                       receiver.syncReceived(),
                       receiver.lastSyncTime());
  // Clear the per-cycle sync flag so we don't re-trigger next loop
  receiver.clearSync();

  // ---- Per-second stats ----
  static unsigned long lastStatTime = 0;
  if (now - lastStatTime >= Config::STATS_INTERVAL_MS) {
    Serial.print("Packets/sec: ");
    Serial.println(receiver.packetCount());
    Serial.print("Dropped: ");
    Serial.print(receiver.droppedCount());
    Serial.print(" Total: ");
    Serial.print(receiver.totalCount());
    Serial.print(" QueueSize: ");
    Serial.print(receiver.queueSize());
    Serial.print(" Syncs: ");
    Serial.print(receiver.syncCount());
    Serial.print(" SyncMode: ");
    Serial.println(receiver.syncMode() ? "ON" : "OFF");
    receiver.resetPacketCount();
    lastStatTime = now;
  }
}
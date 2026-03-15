// Config.h — Shared compile-time constants for the ArborialAnimation Art-Net node.
#pragma once
#include <cstdint>

namespace Config {

// OctoWS2811 LED layout
constexpr int NUM_STRIPS         = 4;       // Pins: 2, 14, 7, 8
constexpr int LEDS_PER_STRIP     = 1000;
constexpr int LEDS_PER_UNIVERSE  = 170;     // 512 DMX channels / 3 (RGB)
constexpr int UNIVERSES_PER_STRIP =
    (LEDS_PER_STRIP + LEDS_PER_UNIVERSE - 1) / LEDS_PER_UNIVERSE;  // 6
constexpr int TOTAL_UNIVERSES    = NUM_STRIPS * UNIVERSES_PER_STRIP; // 24
constexpr int TOTAL_LEDS         = NUM_STRIPS * LEDS_PER_STRIP;     // 4000

// Art-Net
constexpr uint16_t ARTNET_PORT       = 6454;
constexpr int      UDP_QUEUE_CAPACITY = 48;  // ~2 full frames of headroom

// Status LED pins
constexpr int POWER_LED_PIN    = 24;
constexpr int ACTIVITY_LED_PIN = 25;

// Timing
constexpr unsigned long SHOW_TIMEOUT_MS      = 50;   // Force show() if idle
constexpr unsigned long SYNC_TIMEOUT_MS      = 4000; // Revert to immediate mode if no ArtSync received
constexpr unsigned long ACTIVITY_LED_ON_MS   = 50;
constexpr unsigned long ACTIVITY_LED_TOTAL_MS = 70;
constexpr unsigned long STATS_INTERVAL_MS    = 1000;

// Device identity (used in ArtPollReply)
constexpr char NODE_SHORT_NAME[] = "ArborialAnim-T41";
constexpr char NODE_LONG_NAME[]  = "ArborialAnimation Teensy 4.1 Art-Net Node";

}  // namespace Config

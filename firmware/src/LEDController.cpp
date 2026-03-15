// LEDController.cpp — OctoWS2811 pixel buffer management.
#include "LEDController.h"
#include "ArtNetReceiver.h"   // for UniverseSlot definition

// DMA buffers must be at file scope with DMAMEM for Teensy 4.x
DMAMEM static int displayMemory[Config::LEDS_PER_STRIP * 6];
static int        drawingMemory[Config::LEDS_PER_STRIP * 6];

static const int WS_CONFIG = WS2811_RGB | WS2811_800kHz;

// ---------------------------------------------------------------------------
LEDController::LEDController()
    : leds_(Config::LEDS_PER_STRIP,
            displayMemory,
            drawingMemory,
            WS_CONFIG,
            Config::NUM_STRIPS) {}

void LEDController::begin() {
    Serial.println("Initializing OctoWS2811...");
    leds_.begin();

    Serial.println("Clearing all LEDs...");
    for (int i = 0; i < Config::TOTAL_LEDS; i++) {
        leds_.setPixel(i, 0, 0, 0);
    }
    leds_.show();
    Serial.println("OctoWS2811 initialized and cleared!");
}

// ---------------------------------------------------------------------------
bool LEDController::update(UniverseSlot* slots, unsigned long now,
                           bool syncMode, bool syncReceived,
                           unsigned long lastSyncTime) {
    // Apply every dirty slot into the pixel buffer
    bool anyDirty = false;
    for (int u = 0; u < Config::TOTAL_UNIVERSES; u++) {
        if (slots[u].dirty) {
            applyUniverse(u, slots[u].data, slots[u].length);
            slots[u].dirty = false;
            anyDirty = true;
        }
    }

    // Track whether there's data in the pixel buffer waiting to be shown.
    // This survives across update() calls so that when ArtSync arrives in
    // a later loop iteration, we still know a show() is needed.
    if (anyDirty) {
        pendingShow_ = true;
    }

    // Determine whether we're allowed to show.
    // In sync mode we wait for ArtSync, unless the sync timeout has
    // elapsed (meaning the sender crashed or switched to a non-sync
    // source), in which case we fall back to immediate mode.
    bool syncTimedOut = syncMode &&
                        (now - lastSyncTime >= Config::SYNC_TIMEOUT_MS);
    bool shouldShow;

    if (syncMode && !syncTimedOut) {
        // Sync mode active & healthy: show only on ArtSync AND when
        // there's pending data (possibly from a prior drain cycle).
        shouldShow = syncReceived && pendingShow_;
    } else {
        // No sync mode, or sync timed out: original behaviour
        bool timeout = (now - lastShowTime_ >= Config::SHOW_TIMEOUT_MS);
        shouldShow = pendingShow_ || timeout;
    }

    if (shouldShow && !leds_.busy()) {
        leds_.show();
        lastShowTime_ = now;
        pendingShow_ = false;
        return true;
    }

    return false;
}

// ---------------------------------------------------------------------------
void LEDController::applyUniverse(int universe,
                                   const uint8_t* data,
                                   uint16_t length) {
    int stripNum        = universe / Config::UNIVERSES_PER_STRIP;
    int universeInStrip = universe % Config::UNIVERSES_PER_STRIP;

    if (stripNum >= Config::NUM_STRIPS) return;

    int startLED = stripNum * Config::LEDS_PER_STRIP
                 + universeInStrip * Config::LEDS_PER_UNIVERSE;
    int numLEDs  = min((int)(length / 3), Config::LEDS_PER_UNIVERSE);

    for (int i = 0; i < numLEDs; i++) {
        int idx = startLED + i;
        if (idx < Config::TOTAL_LEDS) {
            leds_.setPixel(idx,
                           data[i * 3],
                           data[i * 3 + 1],
                           data[i * 3 + 2]);
        }
    }
}

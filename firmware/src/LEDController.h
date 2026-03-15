// LEDController.h — OctoWS2811 wrapper with universe-slot application.
#pragma once
#include <OctoWS2811.h>
#include "Config.h"

struct UniverseSlot;  // forward declaration (defined in ArtNetReceiver.h)

class LEDController {
public:
    LEDController();

    /// Initialise OctoWS2811 and clear all LEDs to black.
    void begin();

    /// Walk the universe slot array, write every dirty slot into the
    /// OctoWS2811 pixel buffer, clear its dirty flag, then call show()
    /// at the right moment.
    ///
    /// When @p syncMode is true (ArtSync has been seen), show() is only
    /// called when @p syncReceived is true — i.e. after the sender has
    /// transmitted all DMX data for this frame and sent an ArtSync packet.
    /// A fallback timeout (SYNC_TIMEOUT_MS) reverts to immediate mode if
    /// ArtSync stops arriving.
    ///
    /// Returns true if show() was actually called.
    bool update(UniverseSlot* slots, unsigned long now,
                bool syncMode, bool syncReceived,
                unsigned long lastSyncTime);

private:
    /// Map one universe's DMX data into the OctoWS2811 pixel buffer.
    void applyUniverse(int universe, const uint8_t* data, uint16_t length);

    OctoWS2811    leds_;
    unsigned long lastShowTime_  = 0;
    bool          pendingShow_   = false;  // dirty data applied but not yet shown
};

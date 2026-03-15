// ArtNetReceiver.h — Art-Net UDP reception with universe-slot deduplication.
#pragma once
#include <QNEthernet.h>
#include "Config.h"

/// One slot per universe.  The latest DMX payload overwrites any previous
/// data for the same universe, so only the freshest frame is ever applied.
struct UniverseSlot {
    uint8_t  data[512] = {};
    uint16_t length    = 0;
    bool     dirty     = false;
};

class ArtNetReceiver {
public:
    ArtNetReceiver();

    /// Start listening for Art-Net packets.
    void begin();

    /// Stop listening and release the UDP socket.
    void stop();

    bool isListening() const { return listening_; }

    /// Drain every pending packet from the UDP receive queue into the
    /// universe slot array.  For each universe, only the newest data
    /// survives (older duplicates are silently overwritten).
    /// Returns the number of DMX packets deposited.
    int drainQueue();

    /// Access the universe slot array (TOTAL_UNIVERSES elements).
    UniverseSlot*       slots()       { return slots_; }
    const UniverseSlot* slots() const { return slots_; }

    // ---------- ArtSync support ----------
    /// True when an ArtSync packet was received during the last drainQueue().
    bool syncReceived() const { return syncReceived_; }
    /// Clear the sync flag (called after LEDController acts on it).
    void clearSync()          { syncReceived_ = false; }
    /// True once we've ever received an ArtSync, meaning we should wait
    /// for sync before calling show().
    bool syncMode() const     { return syncMode_; }
    /// Timestamp of the last ArtSync reception (millis).
    unsigned long lastSyncTime() const { return lastSyncTime_; }

    // ---------- stats (from QNEthernet + local counter) ----------
    uint32_t      droppedCount()  const;
    uint32_t      totalCount()    const;
    size_t        queueSize()     const;
    unsigned long packetCount()   const { return packetCount_; }
    unsigned long syncCount()     const { return syncCount_; }
    void          resetPacketCount()    { packetCount_ = 0; syncCount_ = 0; }

private:
    void sendArtPollReply();

    qindesign::network::EthernetUDP udp_;
    uint8_t      packetBuf_[530];                       // max Art-Net DMX packet
    UniverseSlot slots_[Config::TOTAL_UNIVERSES];
    bool         listening_    = false;
    unsigned long packetCount_ = 0;
    unsigned long syncCount_   = 0;

    // ArtSync state
    bool          syncReceived_ = false; // set per drainQueue() call
    bool          syncMode_     = false; // latched once first ArtSync arrives
    unsigned long lastSyncTime_ = 0;
};

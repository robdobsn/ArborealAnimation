// ArtNetReceiver.cpp — Art-Net protocol handling + universe-slot buffer.
#include <Arduino.h>
#include "ArtNetReceiver.h"

using namespace qindesign::network;

// Art-Net protocol constants
static const uint8_t  ARTNET_HEADER[8]         = {'A','r','t','-','N','e','t',0};
static const uint16_t ARTNET_DMX_OPCODE        = 0x5000;
static const uint16_t ARTNET_SYNC_OPCODE        = 0x5200;
static const uint16_t ARTNET_POLL_OPCODE       = 0x2000;
static const uint16_t ARTNET_POLL_REPLY_OPCODE = 0x2100;

// ---------------------------------------------------------------------------
ArtNetReceiver::ArtNetReceiver()
    : udp_(Config::UDP_QUEUE_CAPACITY) {}

void ArtNetReceiver::begin() {
    if (!listening_) {
        udp_.begin(Config::ARTNET_PORT);
        listening_ = true;
        Serial.print("Art-Net listening on UDP port ");
        Serial.println(Config::ARTNET_PORT);
    }
}

void ArtNetReceiver::stop() {
    if (listening_) {
        udp_.stop();
        listening_ = false;
        Serial.println("Art-Net UDP listener stopped.");
    }
}

// ---------------------------------------------------------------------------
//  Core drain loop — pull every queued packet and deposit into slots
// ---------------------------------------------------------------------------
int ArtNetReceiver::drainQueue() {
    if (!listening_) return 0;

    int dmxCount = 0;
    syncReceived_ = false;  // reset per drain cycle

    while (udp_.parsePacket() > 0) {
        int len = udp_.read(packetBuf_, sizeof(packetBuf_));

        // Need at least header(8) + opcode(2) + protVer(2) = 12 bytes
        if (len < 12) continue;

        // Verify Art-Net header
        if (memcmp(packetBuf_, ARTNET_HEADER, 8) != 0) continue;

        // OpCode (little-endian, bytes 8-9)
        uint16_t opcode = packetBuf_[8] | (packetBuf_[9] << 8);

        // ArtPoll — reply immediately, then continue draining
        if (opcode == ARTNET_POLL_OPCODE) {
            sendArtPollReply();
            continue;
        }

        // ArtSync — flag it for LEDController
        if (opcode == ARTNET_SYNC_OPCODE) {
            syncReceived_ = true;
            syncMode_     = true;   // latch: once we see ArtSync, stay in sync mode
            lastSyncTime_ = millis();
            ++syncCount_;
            continue;
        }

        // We only handle ArtDmx from here on
        if (opcode != ARTNET_DMX_OPCODE) continue;
        if (len < 18) continue;   // need header + universe + length fields

        // Universe (little-endian, bytes 14-15)
        uint16_t universe = packetBuf_[14] | (packetBuf_[15] << 8);
        if (universe >= Config::TOTAL_UNIVERSES) continue;

        // DMX data length (big-endian, bytes 16-17)
        uint16_t dmxLength = (packetBuf_[16] << 8) | packetBuf_[17];
        if (dmxLength > 512) dmxLength = 512;

        // Copy payload into the universe slot (latest wins)
        uint16_t available = (uint16_t)(len - 18);
        uint16_t copyLen   = (dmxLength < available) ? dmxLength : available;

        UniverseSlot& slot = slots_[universe];
        // Only mark dirty if data actually changed (avoids unnecessary
        // show() calls when round-robin refreshes retransmit identical data).
        if (slot.length != copyLen ||
            memcmp(slot.data, &packetBuf_[18], copyLen) != 0) {
            memcpy(slot.data, &packetBuf_[18], copyLen);
            slot.length = copyLen;
            slot.dirty  = true;
        }

        ++packetCount_;
        ++dmxCount;
    }

    return dmxCount;
}

// ---------------------------------------------------------------------------
//  ArtPollReply — describe this node to the requester
// ---------------------------------------------------------------------------
void ArtNetReceiver::sendArtPollReply() {
    uint8_t reply[239];
    memset(reply, 0, sizeof(reply));

    // Header (bytes 0-7)
    memcpy(reply, ARTNET_HEADER, 8);
    // OpCode (bytes 8-9, little-endian)
    reply[8] = ARTNET_POLL_REPLY_OPCODE & 0xFF;
    reply[9] = (ARTNET_POLL_REPLY_OPCODE >> 8) & 0xFF;

    // IP address (bytes 10-13)
    IPAddress myIP = Ethernet.localIP();
    reply[10] = myIP[0];  reply[11] = myIP[1];
    reply[12] = myIP[2];  reply[13] = myIP[3];

    // Port (bytes 14-15, little-endian)
    reply[14] = Config::ARTNET_PORT & 0xFF;
    reply[15] = (Config::ARTNET_PORT >> 8) & 0xFF;

    // Firmware version (bytes 16-17, big-endian)
    reply[16] = 0;  reply[17] = 1;

    // OEM (bytes 20-21) — 0x00FF = prototype
    reply[20] = 0x00;  reply[21] = 0xFF;

    // Status1 (byte 23) — indicators normal, port-address authority = network
    reply[23] = 0xD0;

    // Short name (bytes 26-43, 18 chars max)
    strncpy((char*)&reply[26], Config::NODE_SHORT_NAME, 18);

    // Long name (bytes 44-107, 64 chars max)
    strncpy((char*)&reply[44], Config::NODE_LONG_NAME, 64);

    // Node report (bytes 108-171, 64 chars)
    snprintf((char*)&reply[108], 64, "#0001 [%lu] %d strips x %d LEDs OK",
             packetCount_, Config::NUM_STRIPS, Config::LEDS_PER_STRIP);

    // NumPorts (bytes 172-173, big-endian)
    reply[172] = 0;
    reply[173] = Config::NUM_STRIPS;

    // Port types (bytes 174-177) & GoodOutput (bytes 182-185)
    for (int i = 0; i < Config::NUM_STRIPS && i < 4; i++) {
        reply[174 + i] = 0x80;   // Output, Art-Net
        reply[182 + i] = 0x80;   // Data is being transmitted
    }

    // MAC address (bytes 201-206)
    uint8_t mac[6];
    Ethernet.macAddress(mac);
    memcpy(&reply[201], mac, 6);

    // Status2 (byte 212) — supports Art-Net 3 (15-bit port-address)
    reply[212] = 0x08;

    // Send
    udp_.beginPacket(udp_.remoteIP(), udp_.remotePort());
    udp_.write(reply, sizeof(reply));
    udp_.endPacket();

    Serial.print("ArtPollReply sent to ");
    Serial.println(udp_.remoteIP());
}

// ---------------------------------------------------------------------------
//  Stats pass-through
// ---------------------------------------------------------------------------
uint32_t ArtNetReceiver::droppedCount() const { return udp_.droppedReceiveCount(); }
uint32_t ArtNetReceiver::totalCount()   const { return udp_.totalReceiveCount(); }
size_t   ArtNetReceiver::queueSize()    const { return udp_.receiveQueueSize(); }

// NetworkManager.h — Ethernet link / DHCP management.
#pragma once
#include <Arduino.h>
#include <QNEthernet.h>

class NetworkManager {
public:
    /// Initialise Ethernet hardware, register callbacks and wait briefly
    /// for link + DHCP.  Non-blocking: the main loop should poll isReady().
    void begin();

    /// True once we have both a link and an IP address.
    bool isReady() const { return linkUp_ && hasIP_; }

    IPAddress localIP() const;

private:
    // QNEthernet callbacks (static trampolines → instance methods)
    static void onLinkState(bool state);
    static void onAddressChanged();

    void handleLinkChange(bool up);
    void handleAddressChange();

    uint8_t mac_[6] = {0xDE, 0xAD, 0xBE, 0xEF, 0xFE, 0xED};
    bool linkUp_ = false;
    bool hasIP_  = false;

    static NetworkManager* instance_;
};

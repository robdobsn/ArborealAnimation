// NetworkManager.cpp — Ethernet link / DHCP management.
#include "NetworkManager.h"

using namespace qindesign::network;

NetworkManager* NetworkManager::instance_ = nullptr;

void NetworkManager::begin() {
    instance_ = this;

    // No setMACAddress(): QNEthernet uses the Teensy 4.1's own factory-programmed MAC
    // (unique per board, PJRC's 04:E9:E5 range). The server learns it from ArtPollReply.
    Ethernet.onLinkState(onLinkState);
    Ethernet.onAddressChanged(onAddressChanged);

    Serial.println("Initializing Ethernet hardware (DHCP)...");
    Ethernet.begin();

    // Brief non-blocking wait for link
    Serial.print("Waiting for Ethernet link");
    uint32_t linkTimeout = millis() + 5000;
    while (!Ethernet.linkState() && millis() < linkTimeout) {
        Serial.print(".");
        delay(500);
    }
    Serial.println();

    if (Ethernet.linkState()) {
        linkUp_ = true;
        Serial.println("Link established!");

        // Brief non-blocking wait for DHCP
        Serial.print("Waiting for IP address from DHCP");
        uint32_t dhcpTimeout = millis() + 10000;
        while (Ethernet.localIP() == IPAddress(0, 0, 0, 0) &&
               millis() < dhcpTimeout) {
            Serial.print(".");
            delay(500);
        }
        Serial.println();

        if (Ethernet.localIP() != IPAddress(0, 0, 0, 0)) {
            hasIP_ = true;
            Serial.print("IP address: ");
            Serial.println(Ethernet.localIP());
        } else {
            Serial.println("No IP yet - will start Art-Net when DHCP completes.");
        }
    } else {
        Serial.println("No link yet - will start when cable is connected.");
    }
}

IPAddress NetworkManager::localIP() const {
    return Ethernet.localIP();
}

// ---- static trampolines ------------------------------------------------

void NetworkManager::onLinkState(bool state) {
    if (instance_) instance_->handleLinkChange(state);
}

void NetworkManager::onAddressChanged() {
    if (instance_) instance_->handleAddressChange();
}

// ---- instance handlers --------------------------------------------------

void NetworkManager::handleLinkChange(bool up) {
    linkUp_ = up;
    Serial.print("[Net] Link ");
    Serial.println(up ? "UP" : "DOWN");

    if (!up) {
        hasIP_ = false;
    } else {
        IPAddress ip = Ethernet.localIP();
        if (ip != IPAddress(0, 0, 0, 0)) {
            hasIP_ = true;
            Serial.print("[Net] Existing IP: ");
            Serial.println(ip);
        } else {
            Serial.println("[Net] Waiting for DHCP...");
        }
    }
}

void NetworkManager::handleAddressChange() {
    IPAddress ip = Ethernet.localIP();
    bool hadIP = hasIP_;
    hasIP_ = (ip != IPAddress(0, 0, 0, 0));

    if (hasIP_) {
        Serial.print("[Net] IP address: ");
        Serial.println(ip);
        Serial.print("[Net] Subnet mask: ");
        Serial.println(Ethernet.subnetMask());
        Serial.print("[Net] Gateway: ");
        Serial.println(Ethernet.gatewayIP());
    } else if (hadIP) {
        Serial.println("[Net] IP address lost.");
    }
}

// ESP32 firmware: the allocator behind a WiFi TCP server (low-level design §3.3.7).
//
// The board counterpart of pc_host/main.cpp: one TCP client at a time on port 5555, each with a fresh core.
// Every '\n'-terminated line goes to the same ProtocolHandler as on the PC, and its reply goes back with '\n'.
// Strategy is fixed at compile time (ALLOC_STRATEGY, see platformio.ini).
//
// Lessons from the WiFi smoke test (docs/00_decisions.md "Hardware"), all three needed for ~18 ms round trips:
//   no modem sleep, TCP no-delay, and one write per reply. The server starts whenever WiFi is connected.
#include <Arduino.h>
#include <WiFi.h>

#include <memory>
#include <string>

#include "alloc/allocator_core.h"
#include "alloc/protocol_handler.h"
#include "alloc/strategy.h"
#include "secrets.h"   // WIFI_SSID, WIFI_PASSWORD (git-ignored; copy secrets.example.h)

#ifndef ALLOC_STRATEGY
#define ALLOC_STRATEGY "marginal"
#endif

namespace {

constexpr uint16_t kPort = 5555;
constexpr size_t kMaxLine = 64 * 1024;   // a config for a big building is a few KB; anything this long is broken

WiFiServer server(kPort);
bool serverStarted = false;

void printHeap(const char* when) {
    Serial.printf("[%s] free heap %u bytes (min ever %u)\n", when, ESP.getFreeHeap(), ESP.getMinFreeHeap());
}

bool sendLine(WiFiClient& client, const std::string& reply) {
    std::string out = reply + "\n";
    return client.write(reinterpret_cast<const uint8_t*>(out.data()), out.size()) == out.size();
}

void serveClient(WiFiClient& client) {
    client.setNoDelay(true);
    Serial.printf("client %s connected\n", client.remoteIP().toString().c_str());

    auto core = std::make_unique<alloc::AllocatorCore>(alloc::makeStrategy(ALLOC_STRATEGY));
    alloc::ProtocolHandler handler(*core);
    std::string buffer;
    uint8_t chunk[1024];
    unsigned long lines = 0;

    while (client.connected()) {
        int n = client.read(chunk, sizeof chunk);
        if (n <= 0) {
            delay(1);
            continue;
        }
        buffer.append(reinterpret_cast<const char*>(chunk), static_cast<size_t>(n));
        size_t nl;
        while ((nl = buffer.find('\n')) != std::string::npos) {
            std::string line = buffer.substr(0, nl);
            buffer.erase(0, nl + 1);
            if (!line.empty() && line.back() == '\r') line.pop_back();
            if (line.empty()) continue;
            const bool isConfig = line.find("\"type\":\"config\"") != std::string::npos;   // diagnostics only
            if (!sendLine(client, handler.handleLine(line))) {
                Serial.println("send failed, dropping client");
                client.stop();
                return;
            }
            ++lines;
            if (isConfig) printHeap("after configure");
        }
        if (buffer.size() > kMaxLine) {
            Serial.println("line too long, dropping client");
            client.stop();
            return;
        }
    }

    int misses = 0;
    for (const auto& car : core->cars()) misses += car.reconcileMisses();
    Serial.printf("client done: %lu lines, %u cars, %d unexplained state reports\n", lines,
                  static_cast<unsigned>(core->cars().size()), misses);
    core.reset();
    printHeap("after client");
}

}  // namespace

void setup() {
    Serial.begin(115200);
    delay(1500);   // let the USB serial come up
    Serial.printf("\n=== Ex3 allocator on %s, strategy %s ===\n", ESP.getChipModel(), ALLOC_STRATEGY);
    printHeap("boot");

    WiFi.mode(WIFI_STA);
    WiFi.setSleep(false);   // modem sleep adds ~50-100 ms per reply
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
    Serial.printf("connecting to \"%s\"...\n", WIFI_SSID);
}

void loop() {
    if (WiFi.status() != WL_CONNECTED) {
        static unsigned long lastMsg = 0;
        if (millis() - lastMsg > 5000) {
            lastMsg = millis();
            Serial.printf("waiting for WiFi (status %d). 2.4 GHz network? right password?\n", WiFi.status());
        }
        delay(50);
        return;
    }
    if (!serverStarted) {
        server.begin();
        serverStarted = true;
        Serial.printf("READY  %s:%u  (python -m simulator run ... --allocator %s:%u)\n",
                      WiFi.localIP().toString().c_str(), kPort, WiFi.localIP().toString().c_str(), kPort);
    }
    static unsigned long lastReport = 0;
    if (millis() - lastReport > 15000) {   // repeat the address for a serial monitor opened late
        lastReport = millis();
        Serial.printf("ip %s  free heap %u\n", WiFi.localIP().toString().c_str(), ESP.getFreeHeap());
    }
    WiFiClient client = server.accept();
    if (client) serveClient(client);
    delay(1);
}

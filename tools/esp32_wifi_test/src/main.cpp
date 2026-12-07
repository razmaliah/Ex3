// WiFi smoke test: join WiFi, print IP / signal / free heap, then echo every line on TCP port 5555.
// The real firmware will pass each line to ProtocolHandler instead of echoing it.
#include <Arduino.h>
#include <WiFi.h>
#include "secrets.h"   // WIFI_SSID, WIFI_PASSWORD (not committed anywhere)

static WiFiServer server(5555);

static void printStatus() {
    Serial.printf("chip %s rev %d, %d MHz, flash %u bytes\n", ESP.getChipModel(), ESP.getChipRevision(),
                  ESP.getCpuFreqMHz(), ESP.getFlashChipSize());
    Serial.printf("free heap %u bytes (min ever %u)\n", ESP.getFreeHeap(), ESP.getMinFreeHeap());
}

void setup() {
    Serial.begin(115200);
    delay(1500);                                  // give the USB serial time to come up
    Serial.println("\n=== ESP32-C6 WiFi test ===");
    printStatus();

    WiFi.mode(WIFI_STA);
    WiFi.setSleep(false);                         // no modem sleep: replies in a few ms instead of ~100 ms
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
    Serial.printf("connecting to \"%s\"", WIFI_SSID);
    unsigned long start = millis();
    while (WiFi.status() != WL_CONNECTED && millis() - start < 20000) {
        delay(500);
        Serial.print(".");
    }
    Serial.println();
    if (WiFi.status() != WL_CONNECTED)
        Serial.printf("WIFI not yet (status %d). Is it a 2.4 GHz network? Is the password right? Still trying...\n",
                      WiFi.status());
}

void loop() {
    // WiFi may come up late (or come back after a drop): start the server whenever we are connected.
    static bool serverStarted = false;
    if (!serverStarted && WiFi.status() == WL_CONNECTED) {
        Serial.printf("WIFI OK  ip %s  signal %d dBm\n", WiFi.localIP().toString().c_str(), WiFi.RSSI());
        server.begin();
        serverStarted = true;
        Serial.println("echo server on port 5555");
        printStatus();
    }
    static unsigned long lastReport = 0;
    if (millis() - lastReport > 10000) {          // repeat the address, so a late serial monitor still sees it
        lastReport = millis();
        if (WiFi.status() == WL_CONNECTED)
            Serial.printf("ip %s  free heap %u\n", WiFi.localIP().toString().c_str(), ESP.getFreeHeap());
    }
    WiFiClient client = server.accept();
    if (!client) return;
    Serial.printf("client %s connected\n", client.remoteIP().toString().c_str());
    client.setNoDelay(true);                      // send each reply at once (no Nagle wait)
    while (client.connected()) {
        if (client.available()) {
            String line = client.readStringUntil('\n');
            String reply = "echo: " + line + "\n";
            client.write(reply.c_str(), reply.length());   // one write per reply, like the real protocol
        }
        delay(1);
    }
    Serial.println("client left");
}

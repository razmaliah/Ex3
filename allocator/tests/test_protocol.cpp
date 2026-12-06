// ProtocolHandler + json_codec (high-level design §2.4, low-level design §3.3.6).
// Same replies as the Python reference simulator/fake_allocator_host.py.
#include <doctest.h>

#include <cmath>

#include "alloc/protocol_handler.h"
#include "test_util.h"

using namespace alloc;

namespace {

std::string exampleConfig() {
    const JsonDocument doc = testutil::loadRepoJson("config/example.config.json");
    std::string compact;
    serializeJson(doc, compact);
    return compact;
}

std::string configLine() { return R"({"type":"config","body":)" + exampleConfig() + "}"; }

bool isError(const std::string& reply) { return reply.rfind(R"({"type":"error","body":{"message":)", 0) == 0; }

struct Fixture {
    AllocatorCore core{makeStrategy("marginal")};
    ProtocolHandler handler{core};
};

}  // namespace

TEST_CASE_FIXTURE(Fixture, "config is acknowledged; requests get a response") {
    CHECK(handler.handleLine(configLine()) == R"({"type":"ack"})");
    CHECK(handler.handleLine(
              R"({"type":"state","body":{"elevator_id":"E1","time_s":0,"floor":0,"queue":[],"persons":0,"load_kg":0}})") ==
          R"({"type":"ack"})");
    CHECK(handler.handleLine(R"({"type":"request","body":{"request_id":"R1","time_s":0.0,"src":0,"dst":15}})") ==
          R"({"type":"response","body":{"request_id":"R1","elevator_id":"E1"}})");
    // E2 only serves 0 and 10..20; E1 is at 0 with R1, E2 is idle at 10, right where this passenger waits
    CHECK(handler.handleLine(R"({"type":"request","body":{"request_id":"R2","time_s":1.5,"src":10,"dst":20}})") ==
          R"({"type":"response","body":{"request_id":"R2","elevator_id":"E2"}})");
}

TEST_CASE_FIXTURE(Fixture, "anything before config is an error") {
    CHECK(isError(handler.handleLine(R"({"type":"request","body":{"request_id":"R1","time_s":0,"src":0,"dst":5}})")));
    CHECK(isError(handler.handleLine(R"({"type":"state","body":{"elevator_id":"E1","time_s":0,"floor":0,"queue":[]}})")));
}

TEST_CASE_FIXTURE(Fixture, "malformed messages are errors, never crashes") {
    handler.handleLine(configLine());
    CHECK(isError(handler.handleLine("not json")));
    CHECK(isError(handler.handleLine("[1,2]")));
    CHECK(isError(handler.handleLine(R"({"type":"request"})")));                          // no body
    CHECK(isError(handler.handleLine(R"({"type":"hello","body":{}})")));
    CHECK(isError(handler.handleLine(R"({"type":"request","body":{},"extra":1})")));
    CHECK(isError(handler.handleLine(R"({"type":5,"body":{}})")));
}

TEST_CASE_FIXTURE(Fixture, "bodies follow the contract strictly") {
    handler.handleLine(configLine());
    // extra key, missing key, wrong types, negative time
    CHECK(isError(handler.handleLine(
        R"({"type":"request","body":{"request_id":"R1","time_s":0,"src":0,"dst":5,"priority":1}})")));
    CHECK(isError(handler.handleLine(R"({"type":"request","body":{"request_id":"R1","time_s":0,"src":0}})")));
    CHECK(isError(handler.handleLine(R"({"type":"request","body":{"request_id":"R1","time_s":"0","src":0,"dst":5}})")));
    CHECK(isError(handler.handleLine(R"({"type":"request","body":{"request_id":"R1","time_s":0,"src":0.5,"dst":5}})")));
    CHECK(isError(handler.handleLine(R"({"type":"request","body":{"request_id":"R1","time_s":-1,"src":0,"dst":5}})")));
    CHECK(isError(handler.handleLine(R"({"type":"request","body":{"request_id":"","time_s":0,"src":0,"dst":5}})")));
    // src == dst, no car serves both floors
    CHECK(isError(handler.handleLine(R"({"type":"request","body":{"request_id":"R1","time_s":0,"src":3,"dst":3}})")));
    CHECK(isError(handler.handleLine(R"({"type":"request","body":{"request_id":"R1","time_s":0,"src":0,"dst":99}})")));
    // state: unknown elevator, extra key, queue not integers
    CHECK(isError(handler.handleLine(R"({"type":"state","body":{"elevator_id":"E9","time_s":0,"floor":0,"queue":[]}})")));
    CHECK(isError(handler.handleLine(
        R"({"type":"state","body":{"elevator_id":"E1","time_s":0,"floor":0,"queue":[],"doors":"open"}})")));
    CHECK(isError(handler.handleLine(R"({"type":"state","body":{"elevator_id":"E1","time_s":0,"floor":0,"queue":["a"]}})")));
}

TEST_CASE_FIXTURE(Fixture, "config: contract §13 rules") {
    const std::string base = exampleConfig();
    auto withChange = [&](const std::string& from, const std::string& to) {
        std::string s = base;
        const auto at = s.find(from);
        REQUIRE(at != std::string::npos);
        s.replace(at, from.size(), to);
        return R"({"type":"config","body":)" + s + "}";
    };
    CHECK(isError(handler.handleLine(withChange(R"("id":"E2")", R"("id":"E1")"))));                   // duplicate id
    CHECK(isError(handler.handleLine(withChange(R"("initial_floor":10)", R"("initial_floor":5)"))));  // not its floor
    CHECK(isError(handler.handleLine(withChange(R"("lobby_floor":0)", R"("lobby_floor":99)"))));      // lobby
    CHECK(isError(handler.handleLine(withChange(R"("seed":42)", R"("seed":42,"mode":"x")"))));         // extra key
    CHECK(isError(handler.handleLine(withChange(R"("min":0.3)", R"("min":3.3)"))));                    // min > mean
    CHECK(isError(handler.handleLine(withChange(R"("floors":{"min":-2,"max":20})",
                                                R"("floors":{"min":5,"max":1})"))));                  // max < min
    CHECK(handler.handleLine(configLine()) == R"({"type":"ack"})");
}

TEST_CASE_FIXTURE(Fixture, "error messages are valid JSON even with quotes") {
    handler.handleLine(configLine());
    const std::string reply =
        handler.handleLine(R"({"type":"state","body":{"elevator_id":"a\"b","time_s":0,"floor":0,"queue":[]}})");
    JsonDocument doc;
    REQUIRE_FALSE(deserializeJson(doc, reply));
    CHECK(std::string(doc["type"].as<const char*>()) == "error");
}

TEST_CASE("numbers are parsed in double precision (local ArduinoJson patch, third_party/README.md)") {
    const char* line = R"({"time_s":3599.99,"a":0.3,"b":12345.67})";
    JsonDocument doc;
    REQUIRE_FALSE(deserializeJson(doc, line));
    // float precision would be off by ~1e-4, ~1e-8 and ~4e-4; double parsing is off by ~1e-16 relative
    CHECK(std::fabs(doc["time_s"].as<double>() - 3599.99) < 1e-9);
    CHECK(std::fabs(doc["a"].as<double>() - 0.3) < 1e-12);
    CHECK(std::fabs(doc["b"].as<double>() - 12345.67) < 1e-9);
}

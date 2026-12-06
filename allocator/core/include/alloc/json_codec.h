// Contract objects <-> JSON (low-level design §3.3.6), with ArduinoJson (works on PC and ESP32).
// Parsing is strict like the contract schema: required keys, types, ranges, no extra keys, plus the
// contract §13 rules the schema cannot check. Any violation throws ProtocolError.
#pragma once

#include <string>

#include <ArduinoJson.h>

#include "alloc/types.h"

namespace alloc {

SimulationConfig parseConfig(JsonVariantConst body);
Request parseRequest(JsonVariantConst body);
ElevatorState parseState(JsonVariantConst body);

std::string encodeResponse(const Response& r);        // {"type":"response","body":{...}}
std::string encodeAck();                              // {"type":"ack"}
std::string encodeError(const std::string& message);  // {"type":"error","body":{"message":...}}

}  // namespace alloc

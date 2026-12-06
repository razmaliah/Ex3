#include "alloc/json_codec.h"

#include <algorithm>
#include <initializer_list>
#include <set>

namespace alloc {

namespace {

[[noreturn]] void fail(const std::string& where, const std::string& what) { throw ProtocolError(where + ": " + what); }

JsonObjectConst object(JsonVariantConst v, const std::string& where) {
    if (!v.is<JsonObjectConst>()) fail(where, "must be an object");
    return v.as<JsonObjectConst>();
}

// Presence of a key. (`if (o[k])` would be false for a present 0 or false value.)
bool has(JsonObjectConst o, const char* key) {
    for (JsonPairConst kv : o)
        if (kv.key() == key) return true;
    return false;
}

// Contract: no extra keys anywhere; required keys must be present.
void checkKeys(JsonObjectConst o, const std::string& where, std::initializer_list<const char*> required,
               std::initializer_list<const char*> optional = {}) {
    for (JsonPairConst kv : o) {
        const std::string key = kv.key().c_str();
        const auto in = [&](std::initializer_list<const char*> list) {
            return std::any_of(list.begin(), list.end(), [&](const char* k) { return key == k; });
        };
        if (!in(required) && !in(optional)) fail(where, "unexpected key '" + key + "'");
    }
    for (const char* k : required)
        if (!has(o, k)) fail(where, std::string("missing key '") + k + "'");
}

std::string str(JsonVariantConst v, const std::string& where, bool nonEmpty = false) {
    if (!v.is<const char*>()) fail(where, "must be a string");
    std::string s = v.as<const char*>();
    if (nonEmpty && s.empty()) fail(where, "must not be empty");
    return s;
}

std::int64_t integer(JsonVariantConst v, const std::string& where) {
    if (!v.is<std::int64_t>()) fail(where, "must be an integer");
    return v.as<std::int64_t>();
}

int int32(JsonVariantConst v, const std::string& where) {
    if (!v.is<int>()) fail(where, "must be an integer");
    return v.as<int>();
}

double number(JsonVariantConst v, const std::string& where) {
    if (!v.is<double>() || v.is<bool>()) fail(where, "must be a number");
    return v.as<double>();
}

double atLeast(double x, double min, bool exclusive, const std::string& where) {
    if (exclusive ? !(x > min) : !(x >= min))
        fail(where, std::string("must be ") + (exclusive ? "> " : ">= ") + std::to_string(min));
    return x;
}

std::vector<int> parseFloors(JsonVariantConst v, const std::string& where) {
    std::vector<int> floors;
    if (v.is<JsonObjectConst>()) {
        JsonObjectConst o = v.as<JsonObjectConst>();
        checkKeys(o, where, {"min", "max"});
        const int lo = int32(o["min"], where + ".min"), hi = int32(o["max"], where + ".max");
        if (hi < lo) fail(where, "max must be >= min");               // contract §13.4
        for (int f = lo; f <= hi; ++f) floors.push_back(f);
    } else if (v.is<JsonArrayConst>()) {
        for (JsonVariantConst f : v.as<JsonArrayConst>()) floors.push_back(int32(f, where + "[]"));
        if (floors.empty()) fail(where, "must not be empty");
        std::sort(floors.begin(), floors.end());
        if (std::adjacent_find(floors.begin(), floors.end()) != floors.end()) fail(where, "floors must be unique");
    } else {
        fail(where, "must be {min, max} or an array of floors");
    }
    return floors;
}

BoardingTime parseBoarding(JsonVariantConst v, const std::string& where) {
    JsonObjectConst o = object(v, where);
    checkKeys(o, where, {"mean", "std", "min"});
    BoardingTime b;
    b.mean = atLeast(number(o["mean"], where + ".mean"), 0, true, where + ".mean");
    b.std = atLeast(number(o["std"], where + ".std"), 0, false, where + ".std");
    b.min = atLeast(number(o["min"], where + ".min"), 0, false, where + ".min");
    if (b.min > b.mean) fail(where, "min must be <= mean");          // contract §13.5
    return b;
}

ElevatorSpec parseElevator(JsonVariantConst v, const std::string& where) {
    JsonObjectConst o = object(v, where);
    checkKeys(o, where,
              {"id", "floors", "initial_floor", "max_weight_kg", "max_persons", "door_open_s", "door_close_s",
               "max_speed_floors_per_s", "acceleration_floors_per_s2", "boarding_time_s"});
    ElevatorSpec e;
    e.id = str(o["id"], where + ".id", true);
    e.floors = parseFloors(o["floors"], where + ".floors");
    e.initialFloor = int32(o["initial_floor"], where + ".initial_floor");
    e.maxWeightKg = atLeast(number(o["max_weight_kg"], where + ".max_weight_kg"), 0, true, where + ".max_weight_kg");
    const auto persons = integer(o["max_persons"], where + ".max_persons");
    if (persons < 1) fail(where + ".max_persons", "must be >= 1");
    e.maxPersons = static_cast<int>(persons);
    e.doorOpenS = atLeast(number(o["door_open_s"], where + ".door_open_s"), 0, false, where + ".door_open_s");
    e.doorCloseS = atLeast(number(o["door_close_s"], where + ".door_close_s"), 0, false, where + ".door_close_s");
    e.maxSpeed = atLeast(number(o["max_speed_floors_per_s"], where + ".max_speed_floors_per_s"), 0, true,
                         where + ".max_speed_floors_per_s");
    e.acceleration = atLeast(number(o["acceleration_floors_per_s2"], where + ".acceleration_floors_per_s2"), 0,
                             true, where + ".acceleration_floors_per_s2");
    e.boarding = parseBoarding(o["boarding_time_s"], where + ".boarding_time_s");
    if (!e.serves(e.initialFloor)) fail(where, "initial_floor is not one of its floors");   // contract §13.3
    return e;
}

std::optional<int> parseMetadata(JsonVariantConst v, const std::string& where) {
    JsonObjectConst o = object(v, where);
    checkKeys(o, where, {}, {"building_type", "lobby_floor", "occupants", "timezone", "notes"});
    if (has(o, "building_type")) {
        static const std::set<std::string> kTypes{"office", "residential", "hotel", "hospital", "mixed"};
        if (!kTypes.count(str(o["building_type"], where + ".building_type")))
            fail(where + ".building_type", "unknown building type");
    }
    if (has(o, "occupants") && integer(o["occupants"], where + ".occupants") < 0) fail(where + ".occupants", "must be >= 0");
    if (has(o, "timezone")) str(o["timezone"], where + ".timezone");
    if (has(o, "notes")) str(o["notes"], where + ".notes");
    if (has(o, "lobby_floor")) return int32(o["lobby_floor"], where + ".lobby_floor");
    return std::nullopt;
}

}  // namespace

SimulationConfig parseConfig(JsonVariantConst body) {
    JsonObjectConst root = object(body, "config");
    checkKeys(root, "config", {"seed", "building"});
    SimulationConfig cfg;
    cfg.seed = integer(root["seed"], "config.seed");

    JsonObjectConst b = object(root["building"], "building");
    checkKeys(b, "building", {"name", "floors", "elevators"}, {"address", "metadata"});
    cfg.building.name = str(b["name"], "building.name", true);
    if (has(b, "address")) str(b["address"], "building.address");
    cfg.building.floors = parseFloors(b["floors"], "building.floors");
    if (has(b, "metadata")) cfg.building.lobbyFloor = parseMetadata(b["metadata"], "building.metadata");

    if (!b["elevators"].is<JsonArrayConst>() || b["elevators"].as<JsonArrayConst>().size() == 0)
        fail("building.elevators", "must be a non-empty array");
    std::set<std::string> ids;
    for (JsonVariantConst ev : b["elevators"].as<JsonArrayConst>()) {
        ElevatorSpec e = parseElevator(ev, "elevator " + std::to_string(cfg.building.elevators.size()));
        if (!ids.insert(e.id).second) fail("elevator " + e.id, "duplicate id");            // contract §13.1
        for (int f : e.floors)                                                             // contract §13.2
            if (!std::binary_search(cfg.building.floors.begin(), cfg.building.floors.end(), f))
                fail("elevator " + e.id, "floor " + std::to_string(f) + " is not a building floor");
        cfg.building.elevators.push_back(std::move(e));
    }
    if (cfg.building.lobbyFloor &&                                                         // contract §13.7
        !std::binary_search(cfg.building.floors.begin(), cfg.building.floors.end(), *cfg.building.lobbyFloor))
        fail("building.metadata.lobby_floor", "is not a building floor");
    return cfg;
}

Request parseRequest(JsonVariantConst body) {
    JsonObjectConst o = object(body, "request");
    checkKeys(o, "request", {"request_id", "time_s", "src", "dst"});
    Request r;
    r.requestId = str(o["request_id"], "request.request_id", true);
    r.timeS = atLeast(number(o["time_s"], "request.time_s"), 0, false, "request.time_s");
    r.src = int32(o["src"], "request.src");
    r.dst = int32(o["dst"], "request.dst");
    return r;
}

ElevatorState parseState(JsonVariantConst body) {
    JsonObjectConst o = object(body, "state");
    checkKeys(o, "state", {"elevator_id", "time_s", "floor", "queue"}, {"persons", "load_kg"});
    ElevatorState s;
    s.elevatorId = str(o["elevator_id"], "state.elevator_id");
    s.timeS = atLeast(number(o["time_s"], "state.time_s"), 0, false, "state.time_s");
    s.floor = int32(o["floor"], "state.floor");
    if (!o["queue"].is<JsonArrayConst>()) fail("state.queue", "must be an array");
    for (JsonVariantConst f : o["queue"].as<JsonArrayConst>()) s.queue.push_back(int32(f, "state.queue[]"));
    if (has(o, "persons")) {
        const auto p = integer(o["persons"], "state.persons");
        if (p < 0) fail("state.persons", "must be >= 0");
        s.persons = static_cast<int>(p);
    }
    if (has(o, "load_kg")) s.loadKg = atLeast(number(o["load_kg"], "state.load_kg"), 0, false, "state.load_kg");
    return s;
}

std::string encodeResponse(const Response& r) {
    JsonDocument doc;
    doc["type"] = "response";
    doc["body"]["request_id"] = r.requestId;
    doc["body"]["elevator_id"] = r.elevatorId;
    std::string out;
    serializeJson(doc, out);
    return out;
}

std::string encodeAck() { return R"({"type":"ack"})"; }

std::string encodeError(const std::string& message) {
    JsonDocument doc;
    doc["type"] = "error";
    doc["body"]["message"] = message;
    std::string out;
    serializeJson(doc, out);
    return out;
}

}  // namespace alloc

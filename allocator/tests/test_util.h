// Helpers shared by the C++ tests.
#pragma once

#include <filesystem>
#include <fstream>
#include <sstream>
#include <stdexcept>
#include <string>

#include <ArduinoJson.h>

#include "alloc/types.h"

namespace testutil {

inline std::string readRepoFile(const std::string& relativePath) {
    const std::string path = std::string(REPO_ROOT) + "/" + relativePath;
    std::ifstream in(std::filesystem::u8path(path), std::ios::binary);   // the path may hold non-ASCII text
    if (!in) throw std::runtime_error("cannot open " + path);
    std::stringstream ss;
    ss << in.rdbuf();
    return ss.str();
}

// Read a JSON file relative to the repository root (REPO_ROOT is set by CMake).
inline JsonDocument loadRepoJson(const std::string& relativePath) {
    JsonDocument doc;
    if (deserializeJson(doc, readRepoFile(relativePath))) throw std::runtime_error("bad JSON in " + relativePath);
    return doc;
}

// A plain car: floors lo..hi, speed 1, acceleration 0.5, doors 2 / 2, boarding mean 1 (the example of §5.7).
inline alloc::ElevatorSpec makeSpec(const std::string& id, int lo = 0, int hi = 10, int initial = 0,
                                    int maxPersons = 13, double maxWeightKg = 1000) {
    alloc::ElevatorSpec s;
    s.id = id;
    for (int f = lo; f <= hi; ++f) s.floors.push_back(f);
    s.initialFloor = initial;
    s.maxPersons = maxPersons;
    s.maxWeightKg = maxWeightKg;
    s.doorOpenS = 2;
    s.doorCloseS = 2;
    s.maxSpeed = 1;
    s.acceleration = 0.5;
    s.boarding = {1.0, 0.0, 0.0};
    return s;
}

}  // namespace testutil

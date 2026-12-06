// One protocol line in -> one reply line out (high-level design §2.4, low-level design §3.3.6).
// Shared by the PC host and the ESP32 firmware. Reference behaviour: simulator/fake_allocator_host.py.
#pragma once

#include <string>

#include "alloc/allocator_core.h"

namespace alloc {

class ProtocolHandler {
public:
    explicit ProtocolHandler(AllocatorCore& core) : core_(core) {}

    // Never throws. Returns one reply line without the trailing '\n'.
    std::string handleLine(const std::string& line);

private:
    AllocatorCore& core_;
};

}  // namespace alloc

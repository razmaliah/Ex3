// allocator_host: the PC stand-in for the ESP32 (low-level design §3.3.7).
//
//   allocator_host [--port 5555] [--strategy marginal|nearest] [--bind 127.0.0.1]
//
// TCP server, one client at a time. Each line received is passed to the ProtocolHandler and its reply is sent
// back followed by '\n' (high-level design §2.4). Every new connection starts with a fresh, unconfigured core.
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <memory>
#include <string>

#include "alloc/allocator_core.h"
#include "alloc/protocol_handler.h"
#include "alloc/strategy.h"

#ifdef _WIN32
#include <winsock2.h>
#include <ws2tcpip.h>
using socket_t = SOCKET;
constexpr socket_t kInvalidSocket = INVALID_SOCKET;
static void closeSocket(socket_t s) { closesocket(s); }
#else
#include <arpa/inet.h>
#include <netinet/in.h>
#include <sys/socket.h>
#include <unistd.h>
using socket_t = int;
constexpr socket_t kInvalidSocket = -1;
static void closeSocket(socket_t s) { close(s); }
#endif

namespace {

struct Options {
    int port = 5555;
    std::string strategy = "marginal";
    std::string bind = "127.0.0.1";
};

void usage() {
    std::cerr << "usage: allocator_host [--port 5555] [--strategy marginal|nearest] [--bind 127.0.0.1]\n";
}

bool parseArgs(int argc, char** argv, Options& opt) {
    for (int i = 1; i < argc; ++i) {
        const std::string a = argv[i];
        if (a == "--help" || a == "-h") return false;
        if (i + 1 >= argc) return false;
        const std::string v = argv[++i];
        if (a == "--port") opt.port = std::atoi(v.c_str());
        else if (a == "--strategy") opt.strategy = v;
        else if (a == "--bind") opt.bind = v;
        else return false;
    }
    return opt.port > 0 && opt.port < 65536;
}

bool sendAll(socket_t s, const std::string& data) {
    std::size_t sent = 0;
    while (sent < data.size()) {
        const int n = send(s, data.data() + sent, static_cast<int>(data.size() - sent), 0);
        if (n <= 0) return false;
        sent += static_cast<std::size_t>(n);
    }
    return true;
}

// Diagnostics when a client leaves: reports the car models could not explain should be 0 with our simulator.
void printSummary(const alloc::AllocatorCore& core) {
    int misses = 0;
    for (const auto& car : core.cars()) misses += car.reconcileMisses();
    std::cerr << "allocator_host: client done, " << core.cars().size() << " cars, " << misses
              << " unexplained state reports" << std::endl;
}

void serveClient(socket_t client, const std::string& strategy) {
    alloc::AllocatorCore core(alloc::makeStrategy(strategy));
    alloc::ProtocolHandler handler(core);
    std::string buffer;
    char chunk[4096];
    for (;;) {
        const int n = recv(client, chunk, sizeof chunk, 0);
        if (n <= 0) {
            printSummary(core);
            return;
        }
        buffer.append(chunk, static_cast<std::size_t>(n));
        std::size_t nl;
        while ((nl = buffer.find('\n')) != std::string::npos) {
            std::string line = buffer.substr(0, nl);
            buffer.erase(0, nl + 1);
            if (!line.empty() && line.back() == '\r') line.pop_back();
            if (line.empty()) continue;
            if (!sendAll(client, handler.handleLine(line) + "\n")) return;
        }
    }
}

}  // namespace

int main(int argc, char** argv) {
    Options opt;
    if (!parseArgs(argc, argv, opt)) {
        usage();
        return 2;
    }
    try {
        alloc::makeStrategy(opt.strategy);
    } catch (const std::exception& e) {
        std::cerr << e.what() << "\n";
        return 2;
    }

#ifdef _WIN32
    WSADATA wsa;
    if (WSAStartup(MAKEWORD(2, 2), &wsa) != 0) {
        std::cerr << "WSAStartup failed\n";
        return 1;
    }
#endif

    socket_t server = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    if (server == kInvalidSocket) {
        std::cerr << "cannot create socket\n";
        return 1;
    }
    int yes = 1;
    setsockopt(server, SOL_SOCKET, SO_REUSEADDR, reinterpret_cast<const char*>(&yes), sizeof yes);

    sockaddr_in addr{};
    addr.sin_family = AF_INET;
    addr.sin_port = htons(static_cast<unsigned short>(opt.port));
    if (inet_pton(AF_INET, opt.bind.c_str(), &addr.sin_addr) != 1) {
        std::cerr << "bad --bind address " << opt.bind << "\n";
        return 2;
    }
    if (bind(server, reinterpret_cast<sockaddr*>(&addr), sizeof addr) != 0 || listen(server, 1) != 0) {
        std::cerr << "cannot listen on " << opt.bind << ":" << opt.port << "\n";
        closeSocket(server);
        return 1;
    }
    std::cerr << "allocator_host: strategy " << opt.strategy << ", listening on " << opt.bind << ":" << opt.port
              << std::endl;

    for (;;) {
        socket_t client = accept(server, nullptr, nullptr);
        if (client == kInvalidSocket) continue;
        serveClient(client, opt.strategy);
        closeSocket(client);
    }
}

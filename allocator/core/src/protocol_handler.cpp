#include "alloc/protocol_handler.h"

#include <exception>

#include "alloc/json_codec.h"

namespace alloc {

std::string ProtocolHandler::handleLine(const std::string& line) {
    try {
        JsonDocument doc;
        const DeserializationError err = deserializeJson(doc, line);
        if (err) return encodeError(std::string("invalid JSON: ") + err.c_str());
        if (!doc.is<JsonObjectConst>()) return encodeError(R"(message must be {"type": ..., "body": ...})");
        JsonObjectConst msg = doc.as<JsonObjectConst>();
        for (JsonPairConst kv : msg) {
            const std::string key = kv.key().c_str();
            if (key != "type" && key != "body") return encodeError(R"(message must be {"type": ..., "body": ...})");
        }
        if (!msg["type"].is<const char*>()) return encodeError("message type must be a string");
        const std::string type = msg["type"].as<const char*>();
        JsonVariantConst body = msg["body"];

        if (type == "config") {
            core_.configure(parseConfig(body));
            return encodeAck();
        }
        if (type != "state" && type != "request") return encodeError("unknown message type '" + type + "'");
        if (!core_.configured()) return encodeError("'" + type + "' before config");
        if (type == "state") {
            core_.onState(parseState(body));
            return encodeAck();
        }
        return encodeResponse(core_.onRequest(parseRequest(body)));
    } catch (const std::exception& e) {
        return encodeError(e.what());
    }
}

}  // namespace alloc

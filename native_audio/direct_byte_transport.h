#pragma once

#include <cstddef>
#include <vector>

namespace srb_direct {

// Moves the inner TLS records without knowing whether the carrier is a TCP
// socket or an already authenticated bridge. The owner controls lifetime.
struct ByteTransport {
    using Read = int (*)(void* carrier, char* data, std::size_t size);
    using Write = int (*)(void* carrier, const char* data, std::size_t size);
    void* carrier = nullptr;
    Read read = nullptr;
    Write write = nullptr;

    bool write_all(const char* data, std::size_t size) const {
        if (!write) return false;
        while (size) {
            const int count = write(carrier, data, size);
            if (count <= 0 || static_cast<std::size_t>(count) > size) return false;
            data += count;
            size -= static_cast<std::size_t>(count);
        }
        return true;
    }

    bool read_more(std::vector<char>& buffer) const {
        if (!read) return false;
        char data[16384];
        const int count = read(carrier, data, sizeof(data));
        if (count <= 0 || static_cast<std::size_t>(count) > sizeof(data)) return false;
        buffer.insert(buffer.end(), data, data + count);
        return true;
    }
};

}  // namespace srb_direct

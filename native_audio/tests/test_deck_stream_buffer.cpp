#include "../deck_stream_buffer.h"
#include <array>
#include <cstdlib>
#include <iostream>

static void check(bool pass) {
    if (!pass) { std::cerr << "stream FIFO invariant failed\n"; std::exit(EXIT_FAILURE); }
}

int main() {
    DeckStreamBuffer q(4);
    const std::array<float, 12> a{1,2,3,4,5,6,7,8,9,10,11,12};
    std::array<float, 8> out{};
    check(q.write(a.data(), 6) == 4 && q.size() == 4);
    check(q.write(a.data() + 8, 2) == 0);
    check(q.read(out.data(), 3) == 3 && out[0] == 1 && out[5] == 6);
    check(q.write(a.data() + 8, 2) == 2);
    out.fill(1);
    check(q.read(out.data(), 4, true) == 3 && out[0] == 8 && out[1] == 9 &&
          out[2] == 10 && out[3] == 11 && out[4] == 12 && out[5] == 13 && out[6] == 1);
    check(q.read(out.data(), 4) == 0);
}

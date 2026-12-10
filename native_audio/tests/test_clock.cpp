#ifdef NDEBUG
#undef NDEBUG
#endif
#include "../srb_clock.cpp"
#include <cassert>

int main() {
    std::array<uint8_t, kPacketSize> req{}, reply{};
    double offset = 0;
    const double sent = 2100000000.0; // Después del cambio de era NTP
    write_stamp(req.data() + 40, sent);
    reply[0] = 0x24;
    reply[1] = 2;
    std::memcpy(reply.data()+24, req.data()+40, 8);
    write_stamp(reply.data()+32, sent+1.020);
    write_stamp(reply.data()+40, sent+1.030);
    assert(sample_offset(req.data(), reply.data(), 48, sent, sent+.050, offset) == Reply::sample);
    assert(std::abs(offset-1) < .00001);
    assert(sample_offset(req.data(), reply.data(), 47, sent, sent+.050, offset) == Reply::invalid);
    ++reply[24];
    assert(sample_offset(req.data(), reply.data(), 48, sent, sent+.050, offset) == Reply::invalid);
    --reply[24];
    reply[1]=0;
    assert(sample_offset(req.data(), reply.data(), 48, sent, sent+.050, offset) == Reply::stop_server);
    assert(srb_clock_offset_us()==0);
    int64_t offset_us=-1, age=0;
    assert(srb_clock_ntp_status(&offset_us, &age)==kIdle && offset_us==0 && age==-1);
    assert(srb_clock_ntp_configure(0, "", 900, 0));
    assert(!srb_clock_ntp_configure(1, "", 900, 0));
    assert(srb_clock_offset_us()==0);
}

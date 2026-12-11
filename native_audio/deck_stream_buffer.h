#pragma once

#include <algorithm>
#include <cstddef>
#include <cstring>
#include <vector>

// Stereo frame FIFO. The caller holds the deck mutex; no allocation occurs
// during playback. Input uses backpressure; the independent emission queue
// may discard its oldest frames if the mixer is stopped or falls behind.
class DeckStreamBuffer {
public:
    explicit DeckStreamBuffer(std::size_t capacity) : samples_(capacity * 2) {}
    std::size_t size() const { return size_; }
    std::size_t capacity() const { return samples_.size() / 2; }
    std::size_t write(const float* pcm, std::size_t frames) {
        frames = std::min(frames, capacity() - size_);
        if (!frames) return 0;
        const auto tail = (head_ + size_) % capacity();
        const auto first = std::min(frames, capacity() - tail);
        std::memcpy(samples_.data() + tail * 2, pcm, first * 2 * sizeof(float));
        std::memcpy(samples_.data(), pcm + first * 2, (frames - first) * 2 * sizeof(float));
        size_ += frames;
        return frames;
    }
    std::size_t read(float* pcm, std::size_t frames, bool add = false) {
        frames = std::min(frames, size_);
        if (!frames) return 0;
        const auto first = std::min(frames, capacity() - head_);
        const float* begin = samples_.data() + head_ * 2;
        if (add) {
            for (std::size_t i = 0; i < first * 2; ++i) pcm[i] += begin[i];
            for (std::size_t i = 0; i < (frames - first) * 2; ++i) pcm[first * 2 + i] += samples_[i];
        } else {
            std::memcpy(pcm, begin, first * 2 * sizeof(float));
            std::memcpy(pcm + first * 2, samples_.data(), (frames - first) * 2 * sizeof(float));
        }
        discard(frames);
        return frames;
    }
    void discard(std::size_t frames) {
        frames = std::min(frames, size_);
        if (!frames) return;
        head_ = (head_ + frames) % capacity();
        size_ -= frames;
    }
private:
    std::vector<float> samples_;
    std::size_t head_ = 0;
    std::size_t size_ = 0;
};

// Cuts a stream of motion data and points into chunks, like gateway/mandeye_gateway/chunks.py does on the scanner.
#pragma once
#include "chunk.h"

#include <functional>

namespace live
{
struct RawPoint
{
    int64_t t; // ns
    float x, y, z; // m; all zero: no echo
    uint8_t bright; // 0 to 31
};

class Chunker
{
public:
    Chunker(int samples, float thin, std::function<void(Chunk&&)> done) : samples_(samples), thin_(thin), done_(std::move(done)) {}
    //! Both in the order of time, and mixed: a chunk ends with the first motion sample of the next one.
    void add(const Motion& motion);
    void add(const RawPoint& point);

private:
    void finish(int64_t end);

    int samples_;
    float thin_;
    std::function<void(Chunk&&)> done_;
    std::vector<Motion> motion_;
    std::vector<RawPoint> points_;
    uint32_t number_ = 0;
};
} // namespace live

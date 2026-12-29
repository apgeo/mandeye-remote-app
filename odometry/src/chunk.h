// What the scanner sends: a tenth of a second of motion data and thinned points. gateway/mandeye_gateway/chunks.py
// makes the same messages and describes them.
#pragma once
#include <array>
#include <cstdint>
#include <string>
#include <vector>

namespace live
{
struct Motion
{
    int64_t t = 0; // ns, lidar clock
    std::array<float, 3> gyro{}; // rad/s
    std::array<float, 3> force{}; // g
};

struct Point
{
    float x = 0, y = 0, z = 0; // m, lidar frame
    uint8_t sample = 0; // the motion sample at or before it
    uint8_t bright = 0; // 0 to 31
};

inline constexpr std::array<float, 5> NEAR_STEPS{ 0.1f, 0.2f, 0.3f, 0.5f, 1.0f };

struct Chunk
{
    uint32_t run = 0; // changes when the scanner's service starts again
    uint32_t number = 0; // consecutive
    bool clock_jumped = false; // the lidar's clock was set just before
    uint16_t missed = 0; // lidar packets lost since the last chunk
    float thin = 0; // m, size of the cells of which one point each was kept; 0: all points
    uint32_t returns = 0; // measurements before thinning
    uint32_t empty = 0; // of these, without an echo
    std::array<uint16_t, 5> near{}; // of these, nearer than NEAR_STEPS
    std::vector<Motion> motion;
    std::vector<Point> points;
};

//! "MLC1" and its content. Throws std::runtime_error for anything damaged.
Chunk read_chunk(const uint8_t* data, size_t size);
std::vector<uint8_t> write_chunk(const Chunk& chunk);

//! The pieces of a chunk between holes in its motion data longer than `longest` seconds, or where its clock goes back. Almost
//! always the chunk itself. Nothing is known about the time in a hole, so a chunk must not be calculated across it.
std::vector<Chunk> pieces(Chunk chunk, double longest);

//! Keeps one point of every cell.
void thin(std::vector<Point>& points, float cell);

//! Thins with larger and larger cells until at most so many are left.
void thin_to(std::vector<Point>& points, float cell, size_t most);
} // namespace live

#include "chunk.h"

#include <ankerl/unordered_dense.h>
#include <algorithm>
#include <cmath>
#include <cstring>
#include <numeric>
#include <stdexcept>

namespace live
{
namespace
{
#pragma pack(push, 1)
struct Head
{
    char kind[4];
    uint32_t size; // of everything after this field
    uint32_t run, number;
    uint64_t begin; // time of the first motion sample
    uint16_t samples, flags, missed, thin_mm;
    uint32_t returns, empty;
    uint16_t near[5], spare;
    uint32_t points;
};
struct Sample
{
    int32_t after; // ns since begin
    float gyro[3], force[3];
};
#pragma pack(pop)
static_assert(sizeof(Head) == 56 && sizeof(Sample) == 28);

// A point in 64 bits: x, y, z in mm (18 bits each, 131 m to every side), motion sample (5), brightness (5)
constexpr int HALF = 1 << 17;

uint64_t pack(const Point& p)
{
    const auto part = [](float v) { return static_cast<uint64_t>(std::clamp<long>(std::lround(v * 1000), 1 - HALF, HALF - 1) + HALF); };
    return part(p.x) | part(p.y) << 18 | part(p.z) << 36 | static_cast<uint64_t>(p.sample & 31) << 54 | static_cast<uint64_t>(p.bright & 31) << 59;
}

Point unpack(uint64_t v)
{
    const auto part = [&](int shift) { return (static_cast<int>(v >> shift & 0x3FFFF) - HALF) * 0.001f; };
    return { part(0), part(18), part(36), static_cast<uint8_t>(v >> 54 & 31), static_cast<uint8_t>(v >> 59) };
}
} // namespace

Chunk read_chunk(const uint8_t* data, size_t size)
{
    Head h;
    if (size < sizeof h)
        throw std::runtime_error("chunk too short");
    std::memcpy(&h, data, sizeof h);
    if (std::memcmp(h.kind, "MLC1", 4) || h.size != size - 8 || h.samples > 32 || h.points > 400'000 ||
        size != sizeof h + h.samples * sizeof(Sample) + h.points * sizeof(uint64_t))
        throw std::runtime_error("damaged chunk");
    Chunk c;
    c.run = h.run;
    c.number = h.number;
    c.clock_jumped = h.flags & 1;
    c.missed = h.missed;
    c.thin = h.thin_mm * 0.001f;
    c.returns = h.returns;
    c.empty = h.empty;
    std::copy(h.near, h.near + 5, c.near.begin());
    const uint8_t* at = data + sizeof h;
    for (int i = 0; i < h.samples; i++, at += sizeof(Sample))
    {
        Sample s;
        std::memcpy(&s, at, sizeof s);
        Motion m{ static_cast<int64_t>(h.begin) + s.after };
        std::copy(s.gyro, s.gyro + 3, m.gyro.begin());
        std::copy(s.force, s.force + 3, m.force.begin());
        c.motion.push_back(m);
    }
    c.points.reserve(h.points);
    for (uint32_t i = 0; i < h.points; i++, at += sizeof(uint64_t))
    {
        uint64_t v;
        std::memcpy(&v, at, sizeof v);
        c.points.push_back(unpack(v));
    }
    return c;
}

std::vector<uint8_t> write_chunk(const Chunk& c)
{
    Head h{ { 'M', 'L', 'C', '1' } };
    const size_t size = sizeof h + c.motion.size() * sizeof(Sample) + c.points.size() * sizeof(uint64_t);
    h.size = static_cast<uint32_t>(size - 8);
    h.run = c.run;
    h.number = c.number;
    h.begin = c.motion.empty() ? 0 : c.motion.front().t;
    h.samples = static_cast<uint16_t>(c.motion.size());
    h.flags = c.clock_jumped;
    h.missed = c.missed;
    h.thin_mm = static_cast<uint16_t>(std::lround(c.thin * 1000));
    h.returns = c.returns;
    h.empty = c.empty;
    std::copy(c.near.begin(), c.near.end(), h.near);
    h.points = static_cast<uint32_t>(c.points.size());
    std::vector<uint8_t> out(size);
    std::memcpy(out.data(), &h, sizeof h);
    uint8_t* at = out.data() + sizeof h;
    for (const Motion& m : c.motion)
    {
        Sample s{ static_cast<int32_t>(m.t - c.motion.front().t) };
        std::copy(m.gyro.begin(), m.gyro.end(), s.gyro);
        std::copy(m.force.begin(), m.force.end(), s.force);
        std::memcpy(at, &s, sizeof s);
        at += sizeof s;
    }
    for (const Point& p : c.points)
    {
        const uint64_t v = pack(p);
        std::memcpy(at, &v, sizeof v);
        at += sizeof v;
    }
    return out;
}

void thin(std::vector<Point>& points, float cell)
{
    if (cell <= 0)
        return;
    const auto part = [cell](float v) { return static_cast<uint64_t>(static_cast<int64_t>(std::floor(v / cell))) & 0x1FFFFF; };
    // Not the first point of a cell, but one from any time of the chunk. Otherwise most points would belong to the first poses,
    // and the way becomes less exact (the invented cave with "fast": 4.6 instead of 3.7 cm).
    ankerl::unordered_dense::set<uint64_t> seen;
    seen.reserve(points.size());
    std::vector<uint8_t> keep(points.size());
    size_t stride = points.size() * 5 / 8 | 1;
    while (std::gcd(stride, points.size()) != 1)
        stride += 2;
    for (size_t i = 0, k = 0; i < points.size(); i++, k = (k + stride) % points.size())
        keep[k] = seen.insert(part(points[k].x) << 42 | part(points[k].y) << 21 | part(points[k].z)).second;
    size_t kept = 0;
    for (size_t i = 0; i < points.size(); i++)
        if (keep[i])
            points[kept++] = points[i];
    points.resize(kept);
}

void thin_to(std::vector<Point>& points, float cell, size_t most)
{
    cell = std::max(cell, 0.02f);
    for (int i = 0; i < 12 && points.size() > most; i++)
    {
        cell *= std::clamp(std::sqrt(static_cast<float>(points.size()) / most), 1.15f, 2.0f); // walls are surfaces
        thin(points, cell);
    }
}
} // namespace live

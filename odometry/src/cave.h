// An invented cave for the speed trial: a passage that closes to a ring, walked round and round. Made on the spot, always
// the same on every machine, so nothing large has to be shipped and the true way is known.
#pragma once
#include "chunk.h"

#include <Eigen/Geometry>
#include <atomic>

namespace live
{
//! What goes wrong, and when, for trying the checks.
struct Fault
{
    enum Kind
    {
        None,
        Smooth, // the passage becomes a straight, smooth tube
        Turn, // the scanner is turned too fast
        Cover, // a hand in front of the lidar
        Gap, // nothing arrives
        Clock, // the lidar's clock is set
        Blind, // hardly any echo
        Shift, // the second round lies `length` metres higher than the first, as if the way had drifted
        Tilt, // gravity turns by `length` degrees within 5 s, as a way that tilts would show it
    } kind = None;
    double begin = 0, length = 0; // s
};

class Cave
{
public:
    static constexpr double RATE = 200, POINTS = 100'000, POINTS_MOST = 200'000; // per second
    static constexpr double BEGIN = 9, LAP = 90; // s: rest and first steps, then every round is the same

    //! @param straight the open passage of simulator/make_replay.py instead of the ring
    //! @param chamber the same way through one large room, with POINTS_MOST. Its walls are so far away that thinning leaves nearly all points, a
    //! passage less than half: the hard case for the speed
    explicit Cave(double thin, bool straight = false, Fault fault = {}, bool chamber = false)
        : thin_(static_cast<float>(thin)), straight_(straight), chamber_(chamber), fault_(fault)
    {
    }

    //! The chunk that begins at 0.1 s * index. For the ring any index is allowed; what repeats is not calculated again.
    Chunk chunk(int64_t index) const;
    Eigen::Isometry3d truth(double t) const;
    //! Calculates all chunks of the first `seconds` (ring: at most one round) on several threads.
    void prepare(double seconds, int threads, std::atomic<float>& progress, const std::atomic<bool>& stop);

private:
    Chunk make(int64_t index) const;
    //! @param about rad, how far round the ring the scanner has come; rounds may differ from each other
    double clearance(const Eigen::Vector3d& p, double about) const;
    double distance(const Eigen::Vector3d& from, const Eigen::Vector3d& ray, double about) const;
    double rise(double b) const;
    Eigen::Vector3d up(double t) const;

    float thin_;
    bool straight_, chamber_;
    Fault fault_;
    std::vector<Chunk> ready_;
};
} // namespace live

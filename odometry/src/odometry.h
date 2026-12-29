// HDMapping's step 1 without files and without an end: one chunk in, one piece of the way out.
//
// The calculation itself is HDMapping's, unchanged. Here is only what its batch program does around it, for the last
// three chunks instead of all of them, and a map that is kept only around the scanner. Nothing grows with the way.
#pragma once
#include "chunk.h"
#include "settings.h"

#include <Eigen/Geometry>
#include <memory>

namespace live
{
enum class State
{
    Waiting, // for data, or still finding out what is up
    Following,
    Lost, // a new part begins; it may not fit the one before
};

struct Step
{
    State state = State::Waiting;
    bool placed = false; // poses are new; false while waiting and for a chunk with too few points
    std::vector<int64_t> times; // ns, one for every motion sample
    std::vector<Eigen::Isometry3d> poses; // lidar to map, z up
    std::vector<Eigen::Vector3f> seen; // the chunk's points in the map
    std::vector<uint8_t> bright;

    // how well it went
    double matched = 0; // share of the points that meet a mapped wall
    double off_wall = 0; // m, how far such points are from it, median
    double hold = 0; // 0 to 1/3: how well the walls determine the worst direction; 0 is not at all
    Eigen::Vector3d loose = Eigen::Vector3d::Zero(); // that direction, in the map
    double speed = 0; // m/s
    double turn = 0; // degrees per second, median in the chunk
    int repetitions = 0;
    bool wide = false; // a large room: fewer points and larger cells
    bool settled = false; // the last repetition changed (almost) nothing
    bool out_of_time = false;
    double wall_ms = 0, cpu_ms = 0;
    size_t used = 0, map_cells = 0;
};

class Odometry
{
public:
    explicit Odometry(const Settings& settings);
    ~Odometry();

    void use(const Preset& preset); // at any time; another map grid costs a moment
    Step add(const Chunk& chunk);

    //! What is known about the wall at a place of the map, for the checks. False if nothing.
    bool wall(const Eigen::Vector3d& place, Eigen::Vector3d& middle, Eigen::Vector3d& normal) const;

private:
    struct Inside;
    std::unique_ptr<Inside> in_;
};
} // namespace live

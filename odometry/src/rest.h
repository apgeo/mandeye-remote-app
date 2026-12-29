// Whether the scanner is held still: then neither its motion sensor shows anything nor does the way go on.
#pragma once
#include "odometry.h"

#include <deque>

namespace live
{
class Rest
{
public:
    explicit Rest(const Settings& settings);
    //! @param now s of data so far  @return for how many seconds it has been still; 0: it moves
    double add(const Chunk& chunk, const Step& step, double now);

private:
    using Six = Eigen::Matrix<double, 6, 1>;
    struct Part
    {
        double t, seconds;
        int count;
        Six sum, squares; // degrees per second and g
        bool placed;
        Eigen::Isometry3d pose;
    };
    double window_, spread_, shake_, creep_, turn_;
    std::deque<Part> parts_;
    double since_ = -1;
};
} // namespace live

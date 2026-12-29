// Moves the way so that it fits where it comes back to an old place. The calculated way itself is never changed: this is what has to be added to it.
#pragma once
#include "places.h"

namespace live
{
//! The surroundings at one place lie on those of an earlier one.
struct Loop
{
    int now = 0, before = 0; // which places
    Eigen::Isometry3d move = Eigen::Isometry3d::Identity(); // from the middle of now to the middle of before, directions as calculated
    double sure = 0; // 0 to 1
};

class Straight
{
public:
    Straight() = default; // changes nothing
    //! Spreads what is missing over the way between both visits. Only turns about the vertical: up is known from gravity.
    //! @param old so many places at the beginning are of an earlier map: they stay as they are, and the others may be anywhere before the first loop
    Straight(const std::vector<PlacePtr>& places, const std::vector<Loop>& loops, const Settings& settings, int old = 0);

    //! From the map as calculated to the map as shown, for what was seen or placed at that time (s of data).
    Eigen::Isometry3d at(double now) const;
    bool nothing() const { return nodes_.empty(); }

private:
    struct Node
    {
        double now;
        Eigen::Vector3d from, to;
        double yaw;
    };
    std::vector<Node> nodes_;
};
} // namespace live

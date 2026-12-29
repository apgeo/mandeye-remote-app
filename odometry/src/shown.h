// The points of the map for the screen: one for each small cell. When there are too many, every second one is given up, evenly everywhere, so
// that a map of any length is seen as a whole.
#pragma once
#include "settings.h"

#include <Eigen/Geometry>
#include <ankerl/unordered_dense.h>

#include <array>
#include <functional>

namespace live
{
//! 0 to 255 for a point in cm, the same for a whole cell of 8 cm. The views calculate the same: gateway/mandeye_gateway/spread.py, tiles.ts, MapTiles.kt
int rank(const Eigen::Vector3i& cm);

class Shown
{
public:
    static constexpr int EARLIER = 1; // in the last byte of a point: it is of the earlier map. Otherwise 0
    using Moves = std::function<Eigen::Isometry3d(size_t place)>; // from the map as calculated to the map as shown

    //! @param out gets the messages "MPM1", "MPM2" and "MPS1", see gateway/mandeye_gateway/track.py
    //! @param keep whether again() will be wanted
    Shown(const Settings& settings, std::vector<uint8_t>& out, bool keep);

    //! @param seen as calculated, in m  @param place which one is growing, never less than before
    void add(const std::vector<Eigen::Vector3f>& seen, const Eigen::Isometry3d& move, size_t place);
    //! The points of the earlier map, in cm. They are sent with again().
    void earlier(std::vector<Eigen::Vector3i> points);
    //! Everything anew after "MPX1", where it belongs now.
    void again(const Moves& moves, bool earlier);

    size_t count() const; // so many points the view has now
    int step() const { return step_; } // of all points there were, it has one in 2 to the power of this

private:
    struct Part // of one place: its points, not straightened
    {
        size_t place;
        Eigen::Vector3i from; // cm
        std::vector<std::array<int16_t, 3>> at; // from there
        Eigen::Vector3i point(const std::array<int16_t, 3>& a) const { return from + Eigen::Vector3i(a[0], a[1], a[2]); }
    };
    bool first(const Eigen::Vector3i& cm);
    void keep(const Eigen::Vector3i& cm, size_t place);
    bool fit(); // has the views give up every second point as often as it takes
    void thin(); // the same for what is kept here
    void send(const std::vector<Eigen::Vector3i>& points, int kind);

    std::vector<uint8_t>& out_;
    const double grid_; // cm
    const size_t most_;
    const bool keep_;
    int step_ = 0;
    // The views give up points by their rank where they are shown. Straightening gives them new ranks, but only where it moves them. So what is kept
    // here for it is thinned as often, but by other bits: then the ranks of what is left are always spread evenly.
    int before_ = 0; // so often it was thinned before the map was last sent anew
    std::array<size_t, 256> counts_{}; // by rank, also those given up
    ankerl::unordered_dense::map<uint64_t, std::array<uint64_t, 8>> cells_; // blocks of 8 x 8 x 8, one bit for each cell that had a point
    std::vector<Part> parts_;
    std::vector<Eigen::Vector3i> old_;
};
} // namespace live

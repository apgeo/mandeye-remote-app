// What the surroundings look like, place by place along the way: small, because it is kept for the whole survey.
#pragma once
#include "odometry.h"

#include <algorithm>
#include <ankerl/unordered_dense.h>
#include <atomic>
#include <cmath>
#include <memory>
#include <optional>

namespace live
{
//! A piece of wall of about a quarter of a metre. The normal looks to the side from which it was seen.
#pragma pack(push, 1)
struct Wall
{
    Wall() = default;
    Wall(const Eigen::Vector3f& p, const Eigen::Vector3f& n)
    {
        for (int k = 0; k < 3; k++)
            at_[k] = static_cast<int16_t>(std::lround(std::clamp(p[k] * 200, -32000.f, 32000.f))), normal_[k] = static_cast<int8_t>(std::lround(n[k] * 127));
    }
    Eigen::Vector3f at() const { return Eigen::Vector3f(at_[0], at_[1], at_[2]) / 200; }
    Eigen::Vector3f normal() const { return Eigen::Vector3f(normal_[0], normal_[1], normal_[2]).normalized(); }

private:
    int16_t at_[3]; // half centimetres
    int8_t normal_[3];
};
#pragma pack(pop)

struct Place
{
    double now = 0; // s of data since the map began; negative: of an earlier map
    double walked = 0; // m, along the way
    int part = 0; // grows when the way broke
    Eigen::Isometry3d pose = Eigen::Isometry3d::Identity(); // as calculated, never corrected; z is up
    std::vector<Wall> walls; // directions as in the map, but from pose.translation()
};
using PlacePtr = std::shared_ptr<const Place>;

//! In a compact form. Reading throws std::runtime_error.
std::vector<uint8_t> write_places(const std::vector<PlacePtr>& places);
std::vector<PlacePtr> read_places(const uint8_t* data, size_t size);

//! Makes a place of every metre walked.
class PlaceMaker
{
public:
    explicit PlaceMaker(const Settings& settings);
    //! @param part see Place  @return a finished place, now and then
    PlacePtr add(const Step& step, int part, double now);
    PlacePtr finish(); // the one that has begun; null: none
    PlacePtr look() const; // the same, and it goes on

private:
    struct Cell
    {
        int count = 0;
        Eigen::Vector3f sum = Eigen::Vector3f::Zero(), from = Eigen::Vector3f::Zero();
        Eigen::Matrix3f squares = Eigen::Matrix3f::Zero();
    };

    double every_, cell_, reach_;
    std::shared_ptr<Place> now_;
    int chunks_ = 0;
    double walked_ = 0;
    ankerl::unordered_dense::map<uint64_t, Cell> cells_;
};

//! The walls around some places that follow each other, ready to be searched.
class Around
{
public:
    static constexpr float CELL = 0.75f; // m; nothing farther away than this is found
    //! @param middle is the zero of what is kept here
    Around(const std::vector<PlacePtr>& places, const Eigen::Vector3d& middle);

    struct Seen
    {
        Eigen::Vector3f at, normal, from; // from: where the scanner was
    };
    const std::vector<Seen>& walls() const { return walls_; }
    const Eigen::Vector3d& middle() const { return middle_; }
    //! The nearest wall that faces the same way. null: none within `reach`
    const Seen* nearest(const Eigen::Vector3f& at, const Eigen::Vector3f& normal, float reach) const;
    //! Whether a wall is between these two points.
    bool between(const Eigen::Vector3f& from, const Eigen::Vector3f& to) const;

private:
    static uint64_t key(const Eigen::Vector3i& c);
    static Eigen::Vector3i cell(const Eigen::Vector3f& p) { return (p / CELL).array().floor().cast<int>(); }

    Eigen::Vector3d middle_;
    std::vector<Seen> walls_; // sorted by cell
    ankerl::unordered_dense::map<uint64_t, std::pair<uint32_t, uint32_t>> cells_; // first and end
};

//! How the walls around the scanner now lie on those from before, and how sure that is.
struct Fit
{
    Eigen::Isometry3d move = Eigen::Isometry3d::Identity(); // from the middle of now to the middle of before
    double share = 0, back = 0; // of the walls of now that lie on one of before, and the other way round
    double through = 0; // share of the lines of sight that go through a wall of the other: impossible, so it is not the same place
    double hold = 0; // how well the walls determine the worst direction, 0 to 1/3
    double second = 0; // the best other position, compared with this one: near 1 means that it could as well be there
    double off = 0; // m, how far the walls that fit are apart, median
    double tilt = 0; // degrees, from the up that was expected
};

struct Range
{
    double yaw = 0, yaw_most = 180; // degrees, around which and how far
    Eigen::Vector3d at = Eigen::Vector3d::Zero(); // the same for the middle
    double side_most = 4, height_most = 2.5; // m
    Eigen::Matrix3d level = Eigen::Matrix3d::Identity(); // before turning by yaw: from the up of now to that of before, as far as it is known
};

//! How well two views of the same walls agree that need no moving, because they follow each other: the best that fit() can reach here.
struct Same
{
    double share = 0, off = 0; // as in Fit
};
Same same(const Around& now, const Around& before);

//! Looks for the position without any first guess but the range. Takes about a tenth of a second.
std::optional<Fit> fit(const Around& now, const Around& before, const Range& range, const std::atomic<bool>& stop);
} // namespace live

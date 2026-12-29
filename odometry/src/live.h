// Everything between the scanner's chunks and the phone's screen: calculation, map to show, checks, choice of preset.
#pragma once
#include "automatic.h"
#include "checks.h"
#include "loops.h"
#include "rest.h"

namespace live
{
class Live
{
public:
    static constexpr int EARLIER = 1; // in the last byte of a point of "MPM1": it is of the earlier map. Otherwise 0

    explicit Live(const Settings& settings);

    //! One message of /v1/chunks: "MLC1", or "MLG1" for chunks that the scanner no longer has. Throws std::runtime_error.
    //! @param waiting seconds of data that have arrived and are not calculated yet
    void add(const uint8_t* message, size_t size, double waiting);
    void add(const Chunk& chunk, double waiting);
    //! The scanner's own position, for the comparison: the content of its "MPP1" message.
    void scanner(int64_t t, const float place[3], const float turn[4], bool sound);
    void heat(int status) { heat_ = status; }

    enum class Loop
    {
        Check, // is this a place that was mapped before?
        Start, // the same, where the way began
        Straighten,
        Undo
    };
    //! What a person asks for. The answer is in numbers() under "loop", and after the last two the whole map comes again.
    void loop(Loop what);
    //! What kept() gave for another recording, before the first chunk: the way goes on in that map if it begins at a place known from there. Throws.
    void earlier(const uint8_t* data, size_t size);
    //! The walls along the way, as the map is shown now. Compact, about 9 KB for each metre; empty before the first metre.
    std::vector<uint8_t> kept() const;
    //! Places that were marked in the map, and where they are after it was straightened. JSON: [[ns of the lidar's clock, x, y, z], ...], and [[x, y, z], ...]
    std::string moved(const std::string& places) const;

    //! What is new for the screen, in the format of gateway/mandeye_gateway/track.py: MPX1, MPP1, MPM1.
    std::vector<uint8_t> take_messages();
    //! JSON: a list of events, see checks.h
    std::string take_events();
    //! JSON: preset, speed and quality of the last chunk
    std::string numbers() const;

    const Step& last() const { return step_; }
    const std::string& preset() const { return automatic_.preset(); }
    const Checks& checks() const { return checks_; }
    const Loops& loops() const { return loops_; }
    double now() const { return now_; } // s of data so far
    //! For how many seconds the scanner has been still; 0: it moves.
    double resting() const { return resting_; }

private:
    void calculate(const Chunk& chunk, double waiting);
    void write(const void* data, size_t size);
    void show(const Step& step);
    void again(); // everything that was shown, where it belongs now
    void event(const Event& e);
    void points(const std::vector<int16_t>& points);

    struct Shown // as calculated, not straightened
    {
        int16_t at[3]; // cm
        uint16_t place;
    };
    struct Point
    {
        double now;
        int64_t t;
        uint32_t status, breaks;
        Eigen::Vector3d at;
        Eigen::Quaterniond turn;
        double walked;
    };
    void write(const Point& p);

    const Settings settings_;
    Odometry odometry_;
    Automatic automatic_;
    Checks checks_;
    Rest rest_;
    Loops loops_;
    Step step_;
    std::vector<uint8_t> messages_;
    nlohmann::json events_ = nlohmann::json::array();
    ankerl::unordered_dense::set<uint64_t> shown_;
    const bool keep_; // points and way, for straightening them
    std::vector<Shown> points_;
    std::vector<int16_t> old_points_; // of the earlier map, as they are sent
    std::vector<Point> way_; // every 20 cm
    Point here_{};
    double loop_until_ = -1;
    Eigen::Vector3d marked_ = Eigen::Vector3d::Zero();
    Eigen::Isometry3d pose_ = Eigen::Isometry3d::Identity();
    double walked_ = 0, now_ = 0, waiting_ = 0, load_ = 0, lost_until_ = -1, resting_ = 0;
    uint32_t breaks_ = 0, run_ = 0, next_ = 0;
    bool lost_ = false; // and nothing is followed since
    uint64_t chunks_ = 0;
    int heat_ = 0, next_event_ = 1;
    int64_t last_t_ = 0;
};
} // namespace live

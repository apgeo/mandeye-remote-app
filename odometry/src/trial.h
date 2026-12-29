// The speed trial: the invented cave through the same code that calculates the real one. Used by the app and on the PC.
#pragma once
#include "cave.h"
#include "live.h"

namespace live
{
//! Times and errors collected over many chunks.
class Record
{
public:
    void add(const Step& step, double truth_offset_s, const Cave* cave);
    void add_truth(const Eigen::Vector3d& ours, const Eigen::Vector3d& truth);
    //! JSON: chunks, ms (median, p95, worst), cpu_ms (the same), faster, error_m (mean, most), matched, breaks
    nlohmann::json numbers() const;

private:
    std::vector<float> wall_, cpu_, matched_;
    std::vector<Eigen::Vector3d> ours_, truth_;
    double covered_ = 0;
    int lost_ = 0, unsettled_ = 0;
};

//! Mean and largest distance after fitting one way onto the other as a whole (turned and moved, not stretched).
std::pair<double, double> compare(const std::vector<Eigen::Vector3d>& a, const std::vector<Eigen::Vector3d>& b);

class Trial
{
public:
    explicit Trial(const std::string& settings);

    //! Makes the cave. Takes a while; progress() goes from 0 to 1.
    void prepare(int threads);
    float progress() const { return progress_; }
    void stop() { stop_ = true; }

    //! One preset without pauses, for `seconds` of the cave.
    std::string race(const std::string& preset, double seconds);
    //! The same in a large chamber, which it makes first. "points": how many of a chunk are left after thinning.
    std::string chamber(const std::string& preset, double seconds, int threads);

    //! As in the cave: one chunk every tenth of a second, for `seconds`; goes on where the last call ended.
    //! @param heat thermal status of Android
    std::string pace(const std::string& preset, double seconds, int heat);
    std::string total() const; // of all pace() calls

private:
    std::string race(const Cave& cave, const std::string& preset, double seconds) const;

    const Settings settings_;
    Cave cave_;
    std::atomic<float> progress_{ 0 };
    std::atomic<bool> stop_{ false };
    std::unique_ptr<Live> live_;
    Record all_;
    int64_t next_ = 0, begun_ = 0;
    int behind_ = 0;
    bool was_behind_ = false;
    double most_behind_ = 0;
    nlohmann::json changes_ = nlohmann::json::array();
};
} // namespace live

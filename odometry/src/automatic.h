// Chooses between the presets: faster when the phone falls behind or gets hot, more exact again when there is room.
#pragma once
#include "settings.h"

namespace live
{
class Automatic
{
public:
    explicit Automatic(const Settings& settings);

    //! @param now s of data  @param load time needed divided by time covered  @param waiting s of data not calculated yet
    //! @param heat thermal status of Android, 0 (none) to 6
    //! @return true if another preset is to be used from now on
    bool add(double now, double load, double waiting, int heat);
    const std::string& preset() const { return names_[at_]; }
    //! Why the last change was made: behind, heat, room; empty before the first.
    const std::string& reason() const { return reason_; }

private:
    bool change(size_t to, const char* reason, double now);

    std::vector<std::string> names_; // from exact to fast
    size_t at_ = 0;
    bool fixed_;
    double behind_, down_, up_, wait_down_, wait_up_, wait_up_first_, wait_up_most_, heat_down_, heat_up_;
    double load_ = -1, busy_since_ = -1, free_since_ = -1, changed_ = 0, went_up_ = -1e9;
    std::string reason_;
};
} // namespace live

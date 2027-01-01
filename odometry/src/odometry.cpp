#include "odometry.h"

#include "lidar_odometry_utils.h"

#include <Core/hash_utils.h>
#include <Eigen/Eigenvalues>
#include <Fusion.h>
#include <chrono>
#include <ctime>
#include <deque>
#include <malloc.h>
#ifdef __ANDROID__
#include <dlfcn.h>
#endif
#include <spdlog/spdlog.h>
#include <tbb/global_control.h>

// These two are not in HDMapping's headers.
bool initialize_lidar_odometry(
    std::vector<WorkerData>&, LidarOdometryParams&, double&, std::atomic<float>&, const std::atomic<bool>&, bool, LookupStats&);
bool process_worker_step_1(
    WorkerData&, const WorkerData&, const WorkerData&, LidarOdometryParams&, const std::atomic<bool>&, int, bool, LookupStats&, bool, int64_t&,
    double&, double&, size_t, std::atomic<float>&, double&);
bool process_worker_step_lidar_odometry_core(
    WorkerData&, const WorkerData&, const WorkerData&, LidarOdometryParams&, const std::atomic<bool>&, int, bool, LookupStats&, bool, int64_t&,
    double&, double&, size_t, std::atomic<float>&, double&, std::vector<Point3Di>&, int&, double&, double&, LidarOdometryHessianChunks&);
bool process_worker_step_update_rgd_after(
    double&, LidarOdometryParams&, std::vector<Point3Di>&, WorkerData&, LookupStats&, std::vector<Point3Di>&, std::optional<Eigen::Affine3d>&);

namespace live
{
namespace
{
using Eigen::Affine3d;
using Eigen::Vector3d;

constexpr double DEGREES = 180.0 / M_PI;

//! Large blocks go back to the system each time by default and come back page by page. That took a third of the whole
//! calculation (PC: 33 instead of 22 ms) while HDMapping asked for two tables of 8 MB for every chunk. Since January 2027
//! it keeps them.
void keep_memory()
{
#ifdef __ANDROID__
    // Only since Android 8, so it is looked up. 1: keep freed memory for a second.
    // -202: keep pieces up to this size too, where the system knows how (Android 12 on). Others ignore it.
    if (const auto set = reinterpret_cast<int (*)(int, int)>(dlsym(RTLD_DEFAULT, "mallopt")))
    {
        set(-100, 1);
        set(-202, 32 << 20);
    }
#else
    mallopt(M_MMAP_THRESHOLD, 32 << 20);
    mallopt(M_TRIM_THRESHOLD, 64 << 20);
#endif
}

double cpu_seconds()
{
    timespec t;
    clock_gettime(CLOCK_THREAD_CPUTIME_ID, &t);
    return t.tv_sec + t.tv_nsec * 1e-9;
}

template<class T>
T median(std::vector<T>& v)
{
    if (v.empty())
        return T{};
    std::nth_element(v.begin(), v.begin() + v.size() / 2, v.end());
    return v[v.size() / 2];
}

double heading(const Eigen::Matrix3d& r)
{
    return std::atan2(r(1, 0), r(0, 0));
}

//! The normal of a mapped cell and how flat it is. HDMapping keeps a normal made from three points; this uses all.
bool plane(const NDT::Bucket& b, Vector3d& normal)
{
    if (b.number_of_points < 6)
        return false;
    Eigen::SelfAdjointEigenSolver<Eigen::Matrix3d> s;
    s.computeDirect(b.cov);
    if (!(s.eigenvalues()(0) < 0.2 * s.eigenvalues()(1)))
        return false;
    normal = s.eigenvectors().col(0);
    if (normal.dot(b.normal_vector) < 0) // that one looks to where it was seen from
        normal = -normal;
    return normal.allFinite();
}
} // namespace

struct Odometry::Inside
{
    const Settings settings;
    LidarOdometryParams p;
    Preset preset{};
    std::unique_ptr<tbb::global_control> threads;

    FusionAhrs tilt; // which way is up, from the motion data; the same filter and use as in HDMapping's calculate_trajectory
    bool tilt_begun = false;
    double last_motion = 0; // s
    Vector3d gyro_error = Vector3d::Zero(); // degrees per second
    Vector3d gyro_sum = Vector3d::Zero(), gyro_squares = Vector3d::Zero();
    int gyro_count = 0;
    double rest_since = 0; // s
    Affine3d rest_pose = Affine3d::Identity(); // at that time
    bool rest_placed = false; // and it is known
    bool correct_gyro = true;
    std::vector<Motion> at_start; // until ready
    double began = 0;
    bool again = false; // that was so before, and a time without data followed
    bool wide = false; // see look_around
    double other_for = 0; // s, for so long the points have said the opposite
    double load = 0; // time needed divided by time covered, over the last second or so
    bool ready = false; // the time of rest at the beginning is over

    WorkerData before, before2; // the last two chunks
    int count = 0; // chunks in this part
    bool first_map = false; // the points of the part's first chunk are waiting in p.initial_points
    Eigen::Matrix3d tilt_before = Eigen::Matrix3d::Identity(); // at the end of the last chunk that was used
    double used_until = 0;
    double hole_at = -1; // s, the last time without data that was bridged
    double turned = 0; // rad about z, from the tilt filter's frame to the map
    Affine3d last = Affine3d::Identity();
    bool been_somewhere = false;
    double unmatched_since = -1;

    LidarOdometryHessianChunks sums;
    LookupStats lookups;
    std::optional<Affine3d> map_updated;
    struct Seen
    {
        std::vector<Eigen::Vector3f> points;
        Vector3d from;
    };
    // One point of every small cube of the map around the scanner, for making the map again with another grid. With the last
    // few seconds alone, a change of preset or of the size of the room would forget the older walls, and the way would drift like a new one.
    std::deque<Seen> recent;
    ankerl::unordered_dense::set<uint64_t> recent_cells;
    size_t recent_count = 0;
    Vector3d cleaned = Vector3d::Zero();

    explicit Inside(const Settings& s) : settings(s)
    {
        spdlog::set_level(spdlog::level::off); // HDMapping reports every chunk
        keep_memory();
        correct_gyro = settings.all()["calculation"]["correct_gyro"].get<bool>();
        const auto c = [&](const char* name) { return settings.number("calculation", name); };
        const int n = static_cast<int>(c("threads"));
        threads = std::make_unique<tbb::global_control>(tbb::global_control::max_allowed_parallelism, n);
        p.useMultithread = n > 1;
        p.real_time_threshold_seconds = c("time_limit_s");
        p.max_distance_lidar = c("far_m");
        p.sliding_window_trajectory_length_threshold = std::numeric_limits<double>::infinity(); // clean() limits the map instead
        p.lidar_odometry_motion_model_x_1_sigma_m = p.lidar_odometry_motion_model_y_1_sigma_m = p.lidar_odometry_motion_model_z_1_sigma_m =
            c("move_sigma_m");
        p.lidar_odometry_motion_model_om_1_sigma_deg = p.lidar_odometry_motion_model_fi_1_sigma_deg =
            p.lidar_odometry_motion_model_ka_1_sigma_deg = c("turn_sigma_deg");
        p.lm_factor_damping = c("damping");
        for (NDT::GridParameters* g : { &p.in_out_params_indoor, &p.in_out_params_outdoor })
            *g = NDT::GridParameters{};
        FusionAhrsInitialise(&tilt);
        tilt.settings.convention = FusionConventionNwu;
        tilt.settings.gain = static_cast<float>(c("tilt_gain"));
        take(settings.preset(settings.first_preset()));
    }

    double near_cells() const { return wide ? preset.wide_near_m : preset.grid_near_m; }
    double far_cells() const { return wide ? preset.wide_far_m : preset.grid_far_m; }

    void take(const Preset& next, bool large = false)
    {
        preset = next;
        wide = large;
        auto& a = p.in_out_params_indoor;
        a.resolution_X = a.resolution_Y = a.resolution_Z = near_cells();
        auto& b = p.in_out_params_outdoor;
        b.resolution_X = b.resolution_Y = b.resolution_Z = far_cells();
        p.nr_iter = preset.repetitions;
        p.convergence_delta_threshold = preset.good_enough;
    }

    //! In a large room the walls are so far away that hardly two points are thinned to one, and the time for a chunk would grow fourfold.
    //! The larger cells make the way less exact, and as many points can be easy or hard. So they are used only where the time is really short.
    void look_around(size_t points, double seconds)
    {
        const bool other = wide ? points < 0.75 * preset.wide_from
                                : points > static_cast<size_t>(preset.wide_from) && load >= settings.number("calculation", "wide_load");
        other_for = other ? other_for + seconds : 0;
        if (!other || (count > 0 && other_for < settings.number("calculation", wide ? "narrow_after_s" : "wide_after_s")))
            return;
        use(preset, !wide);
        other_for = 0;
    }

    void update_map(const std::vector<Point3Di>& points, const Vector3d& seen_from)
    {
        update_rgd_hierarchy(p.in_out_params_indoor, p.buckets_indoor, points, seen_from, p.in_out_params_outdoor, p.buckets_outdoor, lookups);
    }

    void use(const Preset& next, bool large)
    {
        const double near = near_cells(), far = far_cells();
        take(next, large);
        if (p.buckets_indoor.empty() || (near == near_cells() && far == far_cells()))
            return;
        p.buckets_indoor.clear();
        p.buckets_outdoor.clear();
        std::vector<Point3Di> points;
        for (const Seen& s : recent)
        {
            points.assign(s.points.size(), Point3Di{});
            for (size_t i = 0; i < points.size(); i++)
                points[i].point = s.points[i].cast<double>();
            update_map(points, s.from);
        }
    }

    //! The way up and the turning since the last sample.
    Eigen::Matrix3d turn(const Motion& m)
    {
        const double now = m.t * 1e-9;
        const FusionVector gyro = { { static_cast<float>(m.gyro[0] * DEGREES - gyro_error.x()), static_cast<float>(m.gyro[1] * DEGREES - gyro_error.y()),
                                    static_cast<float>(m.gyro[2] * DEGREES - gyro_error.z()) } };
        const FusionVector force = { { m.force[0], m.force[1], m.force[2] } };
        double dt = tilt_begun ? now - last_motion : 1.0 / 200;
        if (dt <= 0 || dt > settings.number("calculation", "new_part_after_s"))
            dt = 1.0 / 200; // the clock has jumped, or nothing is known about the time between
        FusionAhrsUpdateNoMagnetometer(&tilt, gyro, force, static_cast<float>(dt));
        tilt_begun = true;
        last_motion = now;
        const FusionQuaternion q = FusionAhrsGetQuaternion(&tilt);
        return Eigen::Quaterniond(q.element.w, q.element.x, q.element.y, q.element.z).normalized().toRotationMatrix();
    }

    void sum_up(const Chunk& chunk)
    {
        for (const Motion& m : chunk.motion)
        {
            const Vector3d g = Vector3d(m.gyro[0], m.gyro[1], m.gyro[2]) * DEGREES;
            gyro_sum += g;
            gyro_squares += g.cwiseProduct(g);
            gyro_count++;
        }
    }

    //! What the gyroscope shows at rest is its error. Only the spread tells rest: errors of 12 degrees per second have been seen.
    bool at_rest(Vector3d& error)
    {
        error = gyro_sum / gyro_count;
        const Vector3d spread = (gyro_squares / gyro_count - error.cwiseProduct(error)).cwiseMax(0).cwiseSqrt();
        gyro_sum = gyro_squares = Vector3d::Zero();
        gyro_count = 0;
        return spread.norm() < settings.number("calculation", "rest_dps") && error.norm() < settings.number("calculation", "gyro_error_most_dps");
    }

    //! At the beginning the scanner should be at rest. The way up is found once more without the error of the gyroscope.
    void rest(const Chunk& chunk)
    {
        const double hole = at_start.empty() ? 0 : (chunk.motion.front().t - at_start.back().t) * 1e-9;
        if (hole < 0 || hole > settings.number("calculation", "bridge_s")) // what was before it does not count
        {
            at_start.clear();
            gyro_sum = gyro_squares = Vector3d::Zero();
            gyro_count = 0;
            began = 0;
        }
        sum_up(chunk);
        at_start.insert(at_start.end(), chunk.motion.begin(), chunk.motion.end());
        const double now = chunk.motion.back().t * 1e-9;
        if (began == 0)
            began = chunk.motion.front().t * 1e-9;
        if (now - began < settings.number("calculation", again ? "level_s" : "settle_s") - 1e-3 && now >= began)
            return;
        ready = true;
        Vector3d error;
        if (at_rest(error) && correct_gyro && !again) // later there is a way that must agree, see rest_again
        {
            gyro_error = error;
            FusionAhrsReset(&tilt);
            tilt_begun = false;
            for (const Motion& m : at_start)
                turn(m);
        }
        if (again)
            level();
        at_start = {};
    }

    //! The way up from the mean acceleration while the scanner moves. Steps cancel out better than in the filter, which needs many seconds.
    void level()
    {
        const double first = at_start.front().t * 1e-9, half = std::max(1e-3, (at_start.back().t * 1e-9 - first) / 2);
        Eigen::Matrix3d r = Eigen::Matrix3d::Identity(); // to the first sample
        Vector3d up = Vector3d::Zero();
        double before_this = first;
        for (const Motion& m : at_start)
        {
            const double now = m.t * 1e-9;
            const Vector3d turning = (Vector3d(m.gyro[0], m.gyro[1], m.gyro[2]) - gyro_error / DEGREES) * std::max(0.0, now - before_this);
            r *= Eigen::AngleAxisd(turning.norm(), turning.norm() > 0 ? turning.normalized() : Vector3d::UnitZ()).toRotationMatrix();
            up += std::max(0.0, 1 - std::abs(now - first - half) / half) * (r * Vector3d(m.force[0], m.force[1], m.force[2]));
            before_this = now;
        }
        if (!(up.norm() > 0) || !up.allFinite())
            return;
        const Eigen::Quaternionf q = Eigen::Quaterniond::FromTwoVectors(r.transpose() * up, Vector3d::UnitZ()).cast<float>();
        tilt.quaternion = { { q.w(), q.x(), q.y(), q.z() } };
        tilt.initialising = false;
        tilt.rampedGain = tilt.settings.gain;
        tilt_begun = true;
        last_motion = before_this;
    }

    //! Nobody knows how the scanner was turned while no data came. A map that began now would be tilted, so the way up is found anew.
    void level_again()
    {
        ready = false;
        again = true;
        began = 0;
        at_start.clear();
        gyro_sum = gyro_squares = Vector3d::Zero();
        gyro_count = 0;
        FusionAhrsReset(&tilt);
        tilt_begun = false;
    }

    //! The error changes while the lidar warms up (seen: half a degree per second in a minute), so later rests are used too. To the gyroscope an even turn
    //! looks like a rest. So the way must have stood still as well, and what little it turned is taken off. That also mends an error that was wrong.
    void rest_again(const Chunk& chunk)
    {
        const bool placed = count > 0 && used_until == last_motion; // the way is known up to this chunk
        if (gyro_count == 0)
            rest_since = last_motion, rest_pose = last, rest_placed = placed;
        const double known = last_motion - rest_since, lasted = chunk.motion.back().t * 1e-9 - rest_since;
        sum_up(chunk);
        if (lasted >= 0 && lasted < 2)
            return;
        const Affine3d moved = rest_pose.inverse() * last;
        const Eigen::AngleAxisd by(moved.linear());
        Vector3d error;
        if (at_rest(error) && correct_gyro && rest_placed && placed && known > 0 && moved.translation().norm() < settings.number("rest", "creep_m") &&
            by.angle() * DEGREES < settings.number("rest", "creep_deg"))
            gyro_error = error - by.axis() * by.angle() * DEGREES / known;
    }

    void new_part()
    {
        p.buckets_indoor.clear();
        p.buckets_outdoor.clear();
        p.initial_points.clear();
        recent.clear();
        recent_cells.clear();
        recent_count = 0;
        map_updated.reset();
        before = before2 = WorkerData{};
        count = 0;
        first_map = false;
        unmatched_since = -1;
    }

    uint64_t recent_cell(const Eigen::Vector3f& p) const
    {
        const float grid = static_cast<float>(settings.number("calculation", "recent_grid_m"));
        const auto part = [grid](float v) { return static_cast<uint64_t>(static_cast<int64_t>(std::floor(v / grid))) & 0x1FFFFF; };
        return part(p.x()) << 42 | part(p.y()) << 21 | part(p.z());
    }

    void forget(const Seen& s)
    {
        recent_count -= s.points.size();
        for (const Eigen::Vector3f& p : s.points)
            recent_cells.erase(recent_cell(p));
    }

    void remember(const std::vector<Point3Di>& points, const Vector3d& from)
    {
        Seen s{ {}, from };
        for (const Point3Di& q : points)
            if (const Eigen::Vector3f p = q.point.cast<float>(); recent_cells.insert(recent_cell(p)).second)
                s.points.push_back(p);
        recent_count += s.points.size();
        if (!s.points.empty())
            recent.push_back(std::move(s));
        const size_t most = static_cast<size_t>(settings.number("calculation", "recent_points"));
        while (recent_count > most && recent.size() > 1)
        {
            forget(recent.front());
            recent.pop_front();
        }
    }

    //! Forgets the map far away from the scanner, and more of it if it is still too large.
    void clean(const Vector3d& here)
    {
        const size_t most = static_cast<size_t>(settings.number("calculation", "map_cells_most"));
        const size_t now = p.buckets_indoor.size() + p.buckets_outdoor.size();
        if ((here - cleaned).norm() < settings.number("calculation", "map_clean_every_m") && now <= most)
            return;
        cleaned = here;
        const double kept = settings.number("calculation", "map_radius_m");
        for (const Seen& s : recent)
            if ((s.from - here).norm() > kept)
                forget(s);
        std::erase_if(recent, [&](const Seen& s) { return (s.from - here).norm() > kept; });
        for (double radius = settings.number("calculation", "map_radius_m");; radius *= 0.8)
        {
            const auto far = [&](const auto& b) { return (b.second.mean - here).squaredNorm() > radius * radius; };
            std::erase_if(p.buckets_indoor, far);
            std::erase_if(p.buckets_outdoor, far);
            if (p.buckets_indoor.size() + p.buckets_outdoor.size() <= most * 9 / 10 || radius < 3)
                return;
        }
    }

    void judge(Step& out, const std::vector<Point3Di>& points, const WorkerData& w)
    {
        const Vector3d size = Vector3d::Constant(near_cells());
        size_t looked = 0, met = 0;
        std::vector<double> off;
        Eigen::Matrix3d normals = Eigen::Matrix3d::Zero();
        double weight = 0;
        const size_t step = std::max<size_t>(1, points.size() / 600);
        for (size_t i = 0; i < points.size(); i += step)
        {
            const Vector3d at = w.intermediate_trajectory[points[i].index_pose] * points[i].point;
            looked++;
            const auto it = p.buckets_indoor.find(get_rgd_index_3d(at, size));
            if (it == p.buckets_indoor.end() || it->second.number_of_points < 3)
                continue;
            met++;
            Vector3d n;
            if (!plane(it->second, n))
                continue;
            off.push_back(std::abs(n.dot(at - it->second.mean)));
            normals += n * n.transpose();
            weight += 1;
        }
        out.matched = looked ? static_cast<double>(met) / looked : 0;
        out.off_wall = median(off);
        if (weight >= 20)
        {
            Eigen::SelfAdjointEigenSolver<Eigen::Matrix3d> s(normals / weight);
            out.hold = s.eigenvalues()(0);
            out.loose = s.eigenvectors().col(0);
        }
        else
            out.hold = 1.0 / 3; // too few flat places to say anything; "matched" tells that story
    }

    Step add(const Chunk& chunk)
    {
        const auto wall_begin = std::chrono::steady_clock::now();
        const double cpu_begin = cpu_seconds();
        Step out = calculate(chunk);
        out.wall_ms = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - wall_begin).count();
        out.cpu_ms = (cpu_seconds() - cpu_begin) * 1000;
        out.map_cells = p.buckets_indoor.size() + p.buckets_outdoor.size();
        if (out.placed)
            load += 0.2 * (out.wall_ms * 1e6 / std::max<int64_t>(1'000'000, chunk.motion.back().t - chunk.motion.front().t) - load);
        return out;
    }

    Step calculate(const Chunk& chunk)
    {
        Step out;
        const auto c = [&](const char* name) { return settings.number("calculation", name); };
        if (chunk.motion.size() < 3)
            return out;
        const double begin = chunk.motion.front().t * 1e-9, end = chunk.motion.back().t * 1e-9;

        std::vector<float> speeds;
        for (const Motion& m : chunk.motion)
            speeds.push_back(static_cast<float>((Vector3d(m.gyro[0], m.gyro[1], m.gyro[2]) * DEGREES - gyro_error).norm()));
        out.turn = median(speeds);

        // A long time without data, or another clock: what lies between is unknown, so a new part begins at the last place.
        const double usual = (end - begin) / (chunk.motion.size() - 1);
        if (used_until > 0 && (begin <= used_until || begin - used_until > c("new_part_after_s")))
        {
            const bool had_part = count > 0;
            new_part();
            level_again();
            used_until = 0;
            if (had_part)
                out.state = State::Lost;
        }

        if (!ready)
        {
            for (const Motion& m : chunk.motion)
                turn(m);
            rest(chunk);
            return out;
        }
        rest_again(chunk);

        WorkerData now;
        for (const Motion& m : chunk.motion)
        {
            Affine3d pose = Affine3d::Identity();
            pose.linear() = turn(m);
            now.intermediate_trajectory.push_back(pose);
            now.intermediate_trajectory_timestamps.emplace_back(m.t * 1e-9, m.t * 1e-9);
        }
        const Eigen::Matrix3d tilt_first = now.intermediate_trajectory.front().linear(), tilt_last = now.intermediate_trajectory.back().linear();

        // as in compute_step_1
        std::vector<Point3Di> points;
        points.reserve(chunk.points.size());
        const double near2 = c("near_m") * c("near_m"), far = c("far_m");
        const auto keep = [&](const Point& q)
        {
            if (q.x * q.x + q.y * q.y < near2 || q.x * q.x + q.y * q.y > far * far || q.sample >= chunk.motion.size())
                return;
            Point3Di r{};
            r.point = Vector3d(q.x, q.y, q.z);
            r.timestamp = now.intermediate_trajectory_timestamps[q.sample].first;
            r.intensity = q.bright;
            r.index_pose = q.sample;
            points.push_back(r);
        };
        std::vector<Point> fewer = chunk.points;
        if (preset.thin_m > chunk.thin * 1.01)
            thin(fewer, static_cast<float>(preset.thin_m));
        look_around(fewer.size(), (chunk.motion.back().t - chunk.motion.front().t) * 1e-9);
        if (wide)
            thin_to(fewer, static_cast<float>(preset.thin_m), preset.wide_points);
        out.wide = wide;
        std::for_each(fewer.begin(), fewer.end(), keep);
        if (points.size() < static_cast<size_t>(c("points_least")))
            return out; // the next good chunk continues from the last one, by the motion data

        // The first chunk of a part is its first map. HDMapping puts all these points at one pose; here they are turned as
        // the scanner was, because a part may begin while walking.
        if (count == 0 && !first_map)
        {
            for (Point3Di& q : points)
                q.point = tilt_last.transpose() * now.intermediate_trajectory[q.index_pose].linear() * q.point;
            p.initial_points = points;
            first_map = true;
            turned = (been_somewhere ? heading(last.linear()) : 0) - heading(tilt_last); // the first part looks along x
            used_until = end;
            tilt_before = tilt_last;
            return out;
        }

        double none = 0;
        int64_t none_count = 0;
        std::atomic<float> progress{ 0 };
        const std::atomic<bool> pause{ false };
        if (count == 0)
        {
            const Affine3d turn_to_map(Eigen::AngleAxisd(turned, Vector3d::UnitZ()));
            for (Affine3d& pose : now.intermediate_trajectory)
                pose = turn_to_map * pose;
            now.intermediate_trajectory_motion_model = now.intermediate_trajectory;
            p.m_g = now.intermediate_trajectory.front();
            p.m_g.translation() = last.translation();
            std::vector<WorkerData> one{ now };
            initialize_lidar_odometry(one, p, none, progress, pause, false, lookups);
            now = one.front();
            for (Point3Di& q : p.initial_points)
                q.point = p.m_g * q.point;
            remember(std::move(p.initial_points), last.translation());
            p.initial_points.clear();
            cleaned = last.translation();
        }
        else
        {
            // Continue where the last chunk ended. HDMapping does this for a gap too, as if there had been none.
            const double gap = begin - used_until;
            WorkerData from = before, from2 = before2;
            if (gap > c("bridge_s"))
                hole_at = begin;
            if (gap > 2.5 * usual)
            {
                Vector3d move = Vector3d::Zero();
                if (count > 1)
                    move = (before.intermediate_trajectory.back().translation() - before2.intermediate_trajectory.back().translation()) /
                        (before.intermediate_trajectory.size() * usual) * std::min(gap, c("bridge_s"));
                Affine3d& at = from.intermediate_trajectory.back();
                at.linear() = at.linear() * (tilt_before.transpose() * tilt_first);
                at.translation() += move;
                if (count > 1)
                    from2.intermediate_trajectory.back().translation() += move; // the speed stays what it was
            }
            const std::vector<Affine3d> turns = now.intermediate_trajectory;
            now.intermediate_trajectory[0] = from.intermediate_trajectory.back();
            for (size_t k = 1; k < turns.size(); k++)
                now.intermediate_trajectory[k] = now.intermediate_trajectory[k - 1] * (turns[k - 1].inverse() * turns[k]);
            now.intermediate_trajectory_motion_model = now.intermediate_trajectory;
            process_worker_step_1(now, from, from2, p, pause, count, false, lookups, false, none_count, none, none, 3, progress, none);
        }
        now.intermediate_trajectory_motion_model = now.intermediate_trajectory;

        int repetition = 0;
        double change = 0, damping = 1;
        // It writes how well the walls hold this chunk into the list at the place of the chunk's number, and uses the number for nothing else.
        // Number 0 and a list of one keep the memory the same in a long recording.
        p.lidar_hessians.resize(1);
        process_worker_step_lidar_odometry_core(
            now, before, before2, p, pause, 0, false, lookups, false, none_count, none, none, 3, progress, none, points, repetition, change, damping,
            sums);
        out.repetitions = repetition + 1;
        out.settled = change < preset.good_enough;
        out.out_of_time = !out.settled && out.repetitions < preset.repetitions;
        out.used = points.size();

        const Affine3d& here = now.intermediate_trajectory.back();
        bool sound = here.matrix().allFinite();
        if (sound && count > 0)
        {
            out.speed = (here.translation() - last.translation()).norm() / std::max(usual, end - used_until);
            sound = out.speed < settings.check("lost", "speed_mps");
        }
        if (sound)
        {
            judge(out, points, now);
            const bool unmatched = count > 2 && out.matched < settings.check("lost", "matched_share");
            if (!unmatched)
                unmatched_since = -1;
            else if (unmatched_since < 0)
                unmatched_since = begin;
            else
                sound = end - unmatched_since < c("new_part_unmatched_s");
        }
        if (!sound)
        {
            new_part();
            if (hole_at >= 0 && end >= hole_at && end - hole_at < 10) // the way up may still be wrong
                level_again();
            hole_at = -1;
            used_until = 0;
            out.state = State::Lost;
            return out;
        }

        double walked = 0; // stays below the limit, so the map is only added to
        std::vector<Point3Di> unused;
        const uint64_t revision = p.buckets_indoor_revision;
        process_worker_step_update_rgd_after(walked, p, unused, now, lookups, points, map_updated);

        if (out.state != State::Lost)
            out.state = State::Following;
        out.placed = true;
        std::vector<Point3Di> in_map = points;
        for (Point3Di& q : in_map)
        {
            q.point = now.intermediate_trajectory[q.index_pose] * q.point;
            out.seen.push_back(q.point.cast<float>());
            out.bright.push_back(static_cast<uint8_t>(q.intensity));
        }
        // HDMapping leaves out chunks without movement. A map that begins at rest would then have a tenth of a second of points,
        // and since the lidar never looks twice at the same places, few of the next ones would meet them.
        const Eigen::AngleAxisd turned_by(now.intermediate_trajectory.front().linear().transpose() * here.linear());
        const bool filled = p.buckets_indoor_revision == revision && count < 20 && std::abs(turned_by.angle()) * DEGREES < 1;
        if (filled)
            update_map(in_map, now.intermediate_trajectory.front().translation());
        // what is kept for making the map again leaves them out too
        if (filled || recent.empty() || (here.translation() - last.translation()).norm() > 0.01)
            remember(in_map, here.translation());
        for (size_t k = 0; k < chunk.motion.size(); k++)
        {
            out.times.push_back(chunk.motion[k].t);
            out.poses.emplace_back(now.intermediate_trajectory[k].matrix());
        }
        last = here;
        been_somewhere = true;
        used_until = end;
        tilt_before = tilt_last;
        before2 = count == 0 ? now : std::move(before);
        before = std::move(now);
        count++;
        clean(last.translation());
        return out;
    }
};

Odometry::Odometry(const Settings& settings) : in_(std::make_unique<Inside>(settings)) {}
Odometry::~Odometry() = default;

void Odometry::use(const Preset& preset)
{
    in_->use(preset, in_->wide);
}

Step Odometry::add(const Chunk& chunk)
{
    return in_->add(chunk);
}

bool Odometry::wall(const Eigen::Vector3d& place, Eigen::Vector3d& middle, Eigen::Vector3d& normal) const
{
    const auto it = in_->p.buckets_indoor.find(get_rgd_index_3d(place, Eigen::Vector3d::Constant(in_->near_cells())));
    if (it == in_->p.buckets_indoor.end() || !plane(it->second, normal))
        return false;
    middle = it->second.mean;
    return true;
}
} // namespace live

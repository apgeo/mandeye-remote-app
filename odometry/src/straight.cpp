#include "straight.h"

#include <Eigen/SparseCholesky>
#include <algorithm>

namespace live
{
using Eigen::Matrix3d;
using Eigen::Vector3d;

double yaw_of(const Matrix3d& r)
{
    return std::atan2(r(1, 0) - r(0, 1), r(0, 0) + r(1, 1));
}

namespace
{
Matrix3d turn(double yaw)
{
    return Eigen::AngleAxisd(yaw, Vector3d::UnitZ()).toRotationMatrix();
}
} // namespace

Matrix3d level_of(const Matrix3d& r)
{
    return turn(-yaw_of(r)) * r;
}

Straight::Straight(const std::vector<PlacePtr>& places, const std::vector<Loop>& loops, const Settings& s, int old)
{
    if (places.empty() || loops.empty())
        return;
    const double step_m = s.number("loops", "error_m"), step_up = s.number("loops", "error_up_m"), step_yaw = s.number("loops", "error_deg") * M_PI / 180;
    Vector3d lean = Vector3d::Zero();
    int count = 0;
    for (const Loop& l : loops)
        if (l.before < old && l.now >= old)
        {
            const Eigen::AngleAxisd by(level_of(l.move.linear()));
            lean += by.angle() * by.axis(), count++;
        }
    if (count && lean.norm() > 0)
        level_ = Eigen::AngleAxisd(lean.norm() / count, lean.normalized());
    const auto level = [&](int k) { return k < old ? Matrix3d::Identity() : level_; };
    const auto from = [&](int k) -> Vector3d { return level(k) * places[k]->pose.translation(); };
    struct Edge
    {
        int a, b; // b seen from a
        Vector3d d;
        double yaw, level, up, turn; // the last three: weights
        bool loop;
    };
    std::vector<Edge> edges;
    for (int k = 0; k + 1 < static_cast<int>(places.size()); k++)
    {
        const Vector3d d = from(k + 1) - from(k);
        // the error grows with the root of the way; where the way broke, next to nothing is known
        const double w = (k + 1 < old ? 100 : k + 1 == old ? 1e-6 : 1) / std::sqrt(std::max(0.1, d.norm())) / (places[k]->part == places[k + 1]->part ? 1 : 30);
        edges.push_back({ k, k + 1, d, 0, w / step_m, w / step_up, w / step_yaw, false });
    }
    for (const Loop& l : loops)
        edges.push_back({ l.before, l.now, level(l.before) * l.move.translation(), yaw_of(level(l.before) * l.move.linear() * level(l.now).transpose()), 1 / 0.03, 1 / 0.03, 1 / 0.005, true });

    const int n = static_cast<int>(places.size());
    std::vector<Vector3d> at(n);
    std::vector<double> yaw(n, 0);
    for (int k = 0; k < n; k++)
        at[k] = from(k);
    for (const Loop& l : loops)
        if (l.before < old && l.now >= old) // begins from there
        {
            const double r = yaw_of(l.move.linear() * level_.transpose());
            for (int k = old; k < n; k++)
                at[k] = places[l.before]->pose.translation() + l.move.translation() + turn(r) * (at[k] - from(l.now)), yaw[k] = r;
            break;
        }
    using Sparse = Eigen::SparseMatrix<double>;
    Eigen::SimplicialLDLT<Sparse> solver;
    for (int again = 0; again < 8; again++)
    {
        std::vector<Eigen::Triplet<double>> h;
        Eigen::VectorXd g = Eigen::VectorXd::Zero(4 * n);
        for (int k = 0; k < 4; k++)
            h.emplace_back(k, k, 1e12); // the first place stays
        for (const Edge& e : edges)
        {
            const Matrix3d r = turn(yaw[e.a]).transpose();
            const Vector3d d = r * (at[e.b] - at[e.a]);
            Eigen::Matrix<double, 4, 8> j = Eigen::Matrix<double, 4, 8>::Zero();
            Eigen::Vector4d off;
            off << d - e.d, std::remainder(yaw[e.b] - yaw[e.a] - e.yaw, 2 * M_PI);
            j.block<3, 3>(0, 0) = -r;
            j.block<3, 3>(0, 4) = r;
            j(0, 3) = d.y(), j(1, 3) = -d.x(); // turning a turns what is seen from it the other way
            j(3, 3) = -1, j(3, 7) = 1;
            double w = 1;
            if (e.loop) // one that contradicts the others counts less
            {
                const double x = off.head<3>().norm() * e.level;
                w = again < 3 ? 1 : 1 / (1 + x * x / 100);
            }
            const Eigen::Vector4d weight = w * Eigen::Vector4d(e.level * e.level, e.level * e.level, e.up * e.up, e.turn * e.turn);
            const Eigen::Matrix<double, 8, 8> hh = j.transpose() * weight.asDiagonal() * j;
            const Eigen::Matrix<double, 8, 1> gg = j.transpose() * weight.asDiagonal() * off;
            const int index[2] = { 4 * e.a, 4 * e.b };
            for (int a = 0; a < 8; a++)
            {
                g[index[a / 4] + a % 4] -= gg[a];
                for (int b = 0; b < 8; b++)
                    h.emplace_back(index[a / 4] + a % 4, index[b / 4] + b % 4, hh(a, b));
            }
        }
        Sparse m(4 * n, 4 * n);
        m.setFromTriplets(h.begin(), h.end());
        solver.compute(m);
        if (solver.info() != Eigen::Success)
            return;
        const Eigen::VectorXd d = solver.solve(g);
        if (!d.allFinite())
            return;
        for (int k = 0; k < n; k++)
            at[k] += d.segment<3>(4 * k), yaw[k] += d[4 * k + 3];
        if (d.cwiseAbs().maxCoeff() < 1e-5)
            break;
    }
    for (int k = 0; k < n; k++)
        nodes_.push_back({ places[k]->now, from(k), at[k], yaw[k] });
}

Straight Straight::during(double from, double to) const
{
    const auto after = [&](double t) { return std::upper_bound(nodes_.begin(), nodes_.end(), t, [](double v, const Node& n) { return v < n.now; }); };
    auto first = after(from), last = after(to);
    first -= first != nodes_.begin();
    last += last != nodes_.end();
    Straight out;
    out.nodes_.assign(first, last);
    out.level_ = level_;
    return out;
}

Eigen::Isometry3d Straight::at(double now) const
{
    Eigen::Isometry3d m = Eigen::Isometry3d::Identity();
    if (nodes_.empty())
        return m;
    const auto next = std::upper_bound(nodes_.begin(), nodes_.end(), now, [](double t, const Node& n) { return t < n.now; });
    const Node& b = next == nodes_.end() ? nodes_.back() : *next;
    const Node& a = next == nodes_.begin() || (std::prev(next)->now < 0 && now >= 0) ? b : *std::prev(next); // before 0 is the earlier map
    const double part = b.now > a.now ? std::clamp((now - a.now) / (b.now - a.now), 0.0, 1.0) : 0;
    const auto between = [&](const auto& x, const auto& y) { return (x * (1 - part) + y * part).eval(); };
    const Vector3d from = between(a.from, b.from);
    const double yaw = a.yaw * (1 - part) + b.yaw * part;
    // what each of the two would do with this place, mixed
    const Vector3d to = between(a.to + turn(a.yaw) * (from - a.from), b.to + turn(b.yaw) * (from - b.from));
    m.linear() = turn(yaw);
    m.translation() = to - m.linear() * from;
    if (now >= 0)
        m.linear() = m.linear() * level_;
    return m;
}
} // namespace live

#include <algorithm>
#include <cassert>
#include <string>
#include <vector>

namespace kml
{
using TrackId = int;
constexpr TrackId kInvalidTrackId = -1;
}  // namespace kml
namespace geometry
{
using PointWithAltitude = int;
}
namespace base
{
void Unique(auto & values, auto same)
{
  values.erase(std::unique(values.begin(), values.end(), same), values.end());
}
}  // namespace base
constexpr double kMwmPointAccuracy = 0;
bool AlmostEqualAbs(int a, int b, double)
{
  return a == b;
}
using RouteJunctions = std::vector<int>;

struct RoutingManager
{
  std::vector<std::string> m_marks;
  bool m_routeValid = true;
  int m_reads = 0;
  int m_saves = 0;
  RoutingManager * m_bmManager = this;

  RoutingManager & RoutingSession() { return *this; }
  bool GetRouteJunctionPoints(RouteJunctions & out)
  {
    ++m_reads;
    out = {1, 1, 2};
    return m_routeValid;
  }
  auto GetRoutePoints() const { return m_marks; }
  std::string GetNameFromPoint(std::string const & point) const { return point; }
  kml::TrackId SaveRoute(RouteJunctions const & points, std::string const & from, std::string const & to)
  {
    ++m_saves;
    assert((points == RouteJunctions{1, 2}));
    assert(from == "Start" && to == "End");
    return 42;
  }
  kml::TrackId SaveRoute();
};

#include "save_route.inc"

int main()
{
  RoutingManager routing;
  // Removing the marks does not immediately invalidate the built route.
  assert(routing.SaveRoute() == kml::kInvalidTrackId);
  routing.m_marks = {"Start"};
  assert(routing.SaveRoute() == kml::kInvalidTrackId);
  assert(routing.m_saves == 0 && routing.m_reads == 0);
  routing.m_marks.push_back("End");
  routing.m_routeValid = false;
  assert(routing.SaveRoute() == kml::kInvalidTrackId);
  routing.m_routeValid = true;
  assert(routing.SaveRoute() == 42);
  routing.m_marks.insert(routing.m_marks.begin() + 1, "Via");
  assert(routing.SaveRoute() == 42);
  assert(routing.m_saves == 2);
}

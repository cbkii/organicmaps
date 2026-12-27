#pragma once
// Only the environment, graph data and metric projection are synthetic. The
// matcher, motion history, provider and display projection are production code.
#include "routing/current_road_speed_limit.hpp"
#include "routing/free_driving_motion_evidence.hpp"
#include "routing/free_driving_road_matcher.hpp"
#include "routing/position_accumulator.hpp"

#include <cassert>
#include <functional>
#include <optional>

#define CHECK_THREAD_CHECKER(...)
#define LOG(...)

namespace settings
{
template <class T>
bool Get(char const *, T &)
{
  return false;
}
template <class T>
void Update(T const &)
{}
}  // namespace settings
struct Platform
{
  enum class Thread
  {
    File
  };
  template <class F>
  void RunTask(Thread, F)
  {}
};
inline Platform GetPlatform()
{
  return {};
}

struct FeatureID
{
  int id;
  struct
  {
    bool IsAlive() const { return true; }
  } m_mwmId;
  bool operator==(FeatureID const & other) const { return id == other.id; }
};
template <>
struct std::hash<FeatureID>
{
  size_t operator()(FeatureID const & f) const { return f.id; }
};

namespace routing
{
namespace free_driving_snap
{
inline bool IsPointInsideNearbyParkingArea(AreaContext const &, m2::PointD const &)
{
  return false;
}
inline bool ConstrainPointToFreeArea(AreaContext const &, m2::PointD const &, m2::PointD &)
{
  return false;
}
}  // namespace free_driving_snap

struct Edge
{
  int id = 0;
  m2::PointD a, b;
  bool SameRoadSegmentAndDirection(Edge const & other) const { return id == other.id; }
  bool IsForward() const { return id > 0; }
  bool HasRealPart() const { return id != 0; }
  FeatureID GetFeatureId() const { return {std::abs(id)}; }
  int GetSegId() const { return 0; }
  m2::PointD GetStartPoint() const { return a; }
  m2::PointD GetEndPoint() const { return b; }
  m2::PointD GetEndJunction() const { return b; }
  m2::PointD GetDirection() const { return b - a; }
};
struct EdgeProj
{
  Edge m_edge;
  m2::PointD m_point;
};
struct FreeDrivingCorridorProjection
{
  EdgeProj m_projection;
  double m_pathDistanceM;
  size_t m_hops;
};
struct Point
{
  m2::PointD value;
  m2::PointD GetPoint() const { return value; }
};
using EdgeProjectionT = std::pair<Edge, Point>;
struct IRoadGraph
{
  using EdgeListT = std::vector<Edge>;
  mutable int outgoingCalls = 0;
  uint32_t nearestBudget = 0;
  EdgeListT outgoing;
  std::vector<EdgeProjectionT> nearby;
  void GetOutgoingEdges(m2::PointD const & end, EdgeListT & edges) const
  {
    ++outgoingCalls;
    for (auto const & e : outgoing)
      if (e.a == end)
        edges.push_back(e);
  }
  void FindClosestEdges(int, uint32_t limit, std::vector<EdgeProjectionT> & results)
  {
    nearestBudget = limit;
    results.assign(nearby.begin(), nearby.begin() + std::min<size_t>(limit, nearby.size()));
  }
};
struct IndexRouter
{
  IRoadGraph m_roadGraph;
  bool HasRouter() const { return true; }
  bool AreRoadEdgesConnected(Edge const & from, Edge const & to) const { return from.b == to.a; }
  bool GetFreeDrivingRoadMetadata(Edge const &, free_driving_snap::RoadMetadata &) const { return false; }
  double GetFreeDrivingRoadSpeedLimit(Edge const &) { return -1.0; }
  void FindClosestProjectionsToRoad(m2::PointD const &, double, size_t, std::vector<EdgeProj> &);
  void FindFreeDrivingRoadCorridor(EdgeProj const &, m2::PointD const &, double, size_t, size_t,
                                   std::vector<FreeDrivingCorridorProjection> &) const;
};
using AsyncRouter = IndexRouter;
struct RoutingSession
{
  AsyncRouter * m_router = nullptr;
  bool active = false;
  bool IsActive() const { return active; }
  using FreeDrivingAreaContextProvider = std::function<free_driving_snap::AreaContext(m2::PointD const &)>;
#include "free_driving_members.inc"
};
}  // namespace routing

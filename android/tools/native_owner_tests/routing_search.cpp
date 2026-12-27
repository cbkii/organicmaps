// The real RoutesCalculator::Calc, IndexRouter::AreMwmsNear and MWM query templates
// run with deterministic graph, progress and A* boundaries.
#include <cassert>
#include <iostream>
#include <map>
#include <memory>
#include <set>
#include <vector>

#include "base/scope_guard.hpp"
#define LOG(...) ((void)0)

namespace m2
{
struct RectD
{
  bool IsValid() const { return true; }
  void Inflate(double, double) {}
  void Offset(double dx, double) { x += dx; }
  double minX() const { return x - 1; }
  double maxX() const { return x + 1; }
  double x = 0;
};
}  // namespace m2
namespace mercator
{
struct Bounds
{
  static constexpr double kMinX = -180, kMaxX = 180, kRangeX = 360;
};
m2::RectD WrapRectX(m2::RectD rect)
{
  return rect;
}
}  // namespace mercator
namespace ms
{
double DistanceOnEarth(double a, double b)
{
  return b - a;
}
}  // namespace ms
namespace m4
{
template <class T>
struct Tree
{
  mutable int calls = 0;
  template <class F>
  bool ForAnyInRect(m2::RectD rect, F && fn) const
  {
    for (int i = 0; i != 100; ++i)
    {
      ++calls;
      if (fn(i % 50 + (rect.x < 0 ? 50 : 0)))
        return true;
    }
    return false;
  }
  template <class F>
  void ForEachInRect(m2::RectD rect, F && fn) const
  {
    ForAnyInRect(rect, [&](int n)
    {
      fn(n);
      return false;
    });
  }
};
}  // namespace m4
namespace routing
{
using NumMwmId = int;
constexpr double kMwmPointAccuracy = 0.01;
}  // namespace routing
#include "routing_common/num_mwm_tree.hpp"
namespace routing
{
using Segment = int;
using JointSegment = int;
using RouteWeight = double;
constexpr int kVisitPeriod = 1;
constexpr int kCloseMwmPointsDistanceM = 10;
enum class Run
{
  Success,
  NotFound,
  Throw,
  Cancel
};
Run scenario;
int visits = 0;
struct Progress
{
  struct Part
  {
    int from, to;
    double fraction;
  };
  int depth = 0;
  int accepted = 0;
  void AppendSubProgress(Part) { ++depth; }
  void DropLastSubProgress()
  {
    assert(depth == 1);
    --depth;
  }
  void PushAndDropLastSubProgress()
  {
    DropLastSubProgress();
    ++accepted;
  }
};
using ProgressPtrT = std::shared_ptr<Progress>;
struct IndexGraphStarter
{
  int GetPoint(int n, bool) { return n; }
  std::set<int> GetStartMwms() const { return {1}; }
  std::set<int> finish;
  std::set<int> const & GetFinishMwms() const { return finish; }
  struct Junction
  {
    double x;
    double GetLatLon() const { return x; }
  };
  Junction GetStartJunction() const { return {0}; }
  Junction GetFinishJunction() const { return {distance}; }
  double distance = 100;
};
template <typename S>
struct IndexGraphStarterJoints
{
  using Vertex = int;
  using Edge = int;
  using Weight = double;
  explicit IndexGraphStarterJoints(S &) {}
  void Init(int, int) { ++visits; }
  int GetStartJoint() { return 1; }
  int GetFinishJoint() { return 2; }
};
template <typename S>
struct JunctionVisitor
{
  template <typename... T>
  explicit JunctionVisitor(T &&...)
  {}
};
struct AStarLengthChecker
{
  explicit AStarLengthChecker(IndexGraphStarter &) {}
};
template <typename S, typename W>
struct RoutingResult
{
  std::vector<S> m_path;
  W m_distance = 0;
  bool Empty() const { return m_path.empty(); }
};
template <typename... T>
struct AStarAlgorithm
{
  template <typename U, typename V>
  struct Params
  {
    template <typename... P>
    explicit Params(P &&...)
    {}
  };
  enum class Result
  {
    OK,
    Fail
  };
  template <typename P, typename R>
  Result FindPathBidirectional(P &, R & route)
  {
    if (scenario == Run::Throw)
      throw 42;
    if (scenario != Run::Success)
      return Result::Fail;
    route.m_path = {1, 2};
    return Result::OK;
  }
};
template <typename T>
auto ProcessJoints(std::vector<int> const & path, T &)
{
  return path;
}
struct IndexRouter
{
  struct Ids
  {
    Ids const & GetFile(int) const { return *this; }
    int GetName() const { return 0; }
  } ids;
  Ids * m_numMwmIds = &ids;
  m4::Tree<int> tree;
  m4::Tree<int> * m_numMwmTree = &tree;
  double center = 0;
  m2::RectD m_countryRectFn(int) const { return {center}; }
  bool AreMwmsNear(IndexGraphStarter const & starter) const;
  using RoutingResultT = RoutingResult<int, double>;
  struct RoutesCalculator
  {
    struct Delegate
    {
      bool IsCancelled() const { return scenario == Run::Cancel; }
      int GetCancellable() const { return 0; }
    } m_delegate;
    IndexGraphStarter m_starter;
    std::map<std::pair<Segment, Segment>, RoutingResultT> m_cache;
    RoutingResultT const * Calc(Segment const &, Segment const &, ProgressPtrT const &, double);
  };
};
#include "search.inc"
}  // namespace routing
int main()
{
  using namespace routing;
  int failures = 0;
  for (Run run : {Run::Success, Run::NotFound, Run::Throw, Run::Cancel})
  {
    scenario = run;
    visits = 0;
    auto progress = std::make_shared<Progress>();
    IndexRouter::RoutesCalculator calculator;
    try
    {
      auto * route = calculator.Calc(1, 2, progress, 0.5);
      assert((route != nullptr) == (run == Run::Success));
      if (route)
        assert(calculator.Calc(1, 2, progress, 0.5) == route);
      assert(run != Run::Throw);
    }
    catch (int error)
    {
      assert(run == Run::Throw && error == 42);
    }
    assert(progress->accepted == (run == Run::Success));
    std::cout << "case=" << int(run) << " visits=" << visits << " depth=" << progress->depth << '\n';
    failures += visits != (run != Run::Cancel) || progress->depth != 0;
  }
  IndexRouter router;
  IndexGraphStarter graph;
  graph.finish = {0};
  assert(router.AreMwmsNear(graph));
  std::cout << "first hit visits=" << router.tree.calls << '\n';
  failures += router.tree.calls != 1;
  graph.finish = {55};
  assert(!router.AreMwmsNear(graph));
  router.center = 180;
  assert(router.AreMwmsNear(graph));
  std::set<int> ids;
  ForEachNumMwmInRect(router.tree, {180}, [&](int id) { assert(ids.insert(id).second); });
  assert(ids.size() == 100);
  graph.finish = {};
  graph.distance = 3;
  assert(router.AreMwmsNear(graph));
  return failures;
}

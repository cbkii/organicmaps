#include <iostream>
#include "routing/routing_session.hpp"

using namespace routing;

Edge const kIncoming{1, {-120, 0}, {0, 0}};
Edge const kTurn{2, {0, 0}, {0, 100}};
Edge const kReverse{-1, {0, 0}, {-120, 0}};

void CheckSearchBounds()
{
  IndexRouter router;
  auto & graph = router.m_roadGraph;
  graph.outgoing = {kReverse, kTurn};
  std::vector<FreeDrivingCorridorProjection> corridor;
  auto search = [&](double from, size_t budget)
  { router.FindFreeDrivingRoadCorridor({kIncoming, {-from, 0}}, {-from, 0}, 60, budget, 4, corridor); };
  search(60.01, 8);
  assert(corridor.size() == 1 && graph.outgoingCalls == 0);
  search(2, 1);
  assert(corridor.size() == 1 && graph.outgoingCalls == 0);
  search(60, 8);
  // Exact equality reaches the junction. Returning 60 m down the reverse edge
  // would consume 120 m and must remain outside the projection budget.
  assert(corridor.size() == 2 && corridor.back().m_projection.m_edge.id == kTurn.id && graph.outgoingCalls == 1);
  graph.nearby = {{kIncoming, {}}, {kReverse, {}}, {kTurn, {}}};
  std::vector<EdgeProj> nearest;
  router.FindClosestProjectionsToRoad({}, 10, 2, nearest);
  assert(nearest.size() == 2 && nearest[0].m_edge.id == 1 && nearest[1].m_edge.id == -1);
  assert(graph.nearestBudget == 2);
}

void TestDelayedExitAndRoadside()
{
  IndexRouter router;
  auto & graph = router.m_roadGraph;
  graph.outgoing = {kReverse};
  RoutingSession session;
  session.m_router = &router;
  session.SetFreeDrivingRoadSnapEnabled(true);
  location::GpsInfo fix;
  fix.m_horizontalAccuracy = 3;
  fix.m_speed = 4;
  fix.m_timestamp = 100;
  auto observe = [&](double x)
  {
    fix.m_timestamp++;
    fix.m_monotonicTimestamp = fix.m_timestamp;
    fix.m_longitude = x;
    fix.m_latitude = 1.2;
    graph.nearby = {{kIncoming, {{x, 0}}}};
    session.ObserveFreeDrivingLocation(fix);
  };
  for (double x = -92; x <= -16; x += 4)
    observe(x);
  assert(session.m_freeDrivingDisplayCorridor.size() == 1);
  location::GpsInfo display;
  assert(session.ProjectFreeDrivingLocationToRoadGraph(fix, display));
  assert(display.m_latitude == 0 && std::abs(display.m_longitude + 16) < 0.01);
  // A reverse edge, a disconnected parallel road and a second-hop continuation
  // cannot take the first turn's slot. Do not re-query the graph to fill it.
  graph.outgoing.push_back({3, {-120, 2}, {0, 2}});
  graph.outgoing.push_back({4, {0, 8}, {0, 30}});
  graph.outgoing.push_back({5, {0, 0}, {0, 8}});
  observe(-12);
  assert(session.m_freeDrivingDisplayCorridor.size() == 2);
  assert(session.m_freeDrivingDisplayCorridor[1].id == 5);
  session.active = true;
  observe(-8);
  assert(session.m_freeDrivingDisplayCorridor.empty());
  session.active = false;
  observe(-4);
  assert(!session.m_freeDrivingDisplayCorridor.empty());
}

void TestTurn(double approach, double crawl, bool withReverse)
{
  IndexRouter router;
  auto & graph = router.m_roadGraph;
  if (withReverse)
    graph.outgoing.push_back(kReverse);
  graph.outgoing.push_back(kTurn);
  RoutingSession session;
  session.m_router = &router;
  session.SetFreeDrivingRoadSnapEnabled(true);
  location::GpsInfo fix;
  fix.m_horizontalAccuracy = 2.0;
  fix.m_timestamp = 100;
  auto observe = [&](double x, double y, double speed)
  {
    fix.m_speed = speed;
    fix.m_timestamp += 1;
    fix.m_monotonicTimestamp = fix.m_timestamp;
    fix.m_longitude = x;
    fix.m_latitude = y;
    graph.nearby = {{kIncoming, {{x, 0}}}};
    if (x >= -10)
      graph.nearby.push_back({kTurn, {{0, y}}});
    session.ObserveFreeDrivingLocation(fix);
  };
  for (double x = -approach; x < 0; x += 4)
    observe(x, 0, 4);
  assert(session.m_freeDrivingProjectionSeeded);
  observe(0, 0, 0);
  location::GpsInfo display;
  int const steps = std::lround(9.6 / crawl);
  for (int i = 1; i <= steps + 12; ++i)
  {
    observe(0, std::min(i, steps) * crawl, i <= steps ? crawl : 0);
    assert(session.ProjectFreeDrivingLocationToRoadGraph(fix, display));
  }
  std::cerr << "approach=" << approach << " crawl=" << crawl << " reverse=" << withReverse
            << " accepted=" << session.m_freeDrivingProjection.m_edge.id
            << " corridor=" << session.m_freeDrivingDisplayCorridor.size() << " displayed=" << display.m_latitude
            << std::endl;
  assert(std::abs(display.m_latitude - 9.6) < 0.01);
  assert(session.m_freeDrivingProjection.m_edge.id == kIncoming.id);
  assert(!session.GetCurrentRoadSpeedLimit());
  auto const calls = graph.outgoingCalls;
  for (int i = 0; i < 20; ++i)
    assert(session.ProjectFreeDrivingLocationToRoadGraph(fix, display));
  assert(graph.outgoingCalls == calls);
  session.active = true;
  assert(!session.ProjectFreeDrivingLocationToRoadGraph(fix, display));
  session.active = false;
  session.SetFreeDrivingRoadSnapEnabled(false);
  assert(!session.ProjectFreeDrivingLocationToRoadGraph(fix, display));
}

int main(int argc, char **)
{
  if (argc > 1)
  {
    CheckSearchBounds();
    TestDelayedExitAndRoadside();
  }
  else
    for (double approach : {50.0, 90.0})
      for (double speed : {0.6, 0.8})
        for (bool reverse : {false, true})
          TestTurn(approach, speed, reverse);
}

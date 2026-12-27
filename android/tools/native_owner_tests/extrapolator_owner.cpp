#include "map/extrapolation/extrapolator.hpp"
#include "platform/platform.hpp"

#include <cassert>
#include <cmath>
#include <vector>

int main()
{
  using extrapolation::Extrapolator;
  auto & tasks = GetPlatform();
  std::vector<double> times;
  Extrapolator owner([&](location::GpsInfo const & fix) { times.push_back(fix.m_timestamp); });
  assert(tasks.queue.empty());

  location::GpsInfo fix;
  fix.m_source = location::EAndroidNative;
  fix.m_timestamp = 10.0;
  owner.OnLocationUpdate(fix);
  tasks.Drain();
  assert(times.size() == 1 && times.back() == 10.0);
  assert(tasks.delays == 0);

  owner.Enable(true);
  fix.m_timestamp = 11.0;
  fix.m_longitude = 0.0001;
  owner.OnLocationUpdate(fix);
  tasks.Drain();
  auto constexpr ticks = Extrapolator::kMaxExtrapolationTimeMs / Extrapolator::kExtrapolationPeriodMs;
  assert(times.size() == 1 + ticks && tasks.delays == ticks - 1);
  for (size_t i = 0; i < ticks; ++i)
    assert(std::abs(times[1 + i] - (11.0 + i * 0.2)) < 1e-6);

  // Invalidate both a queued GUI delivery and the delayed background continuation.
  times.clear();
  fix.m_timestamp = 12.0;
  owner.OnLocationUpdate(fix);
  tasks.Step();
  owner.Reset();
  tasks.Drain();
  assert(times.empty());

  fix.m_timestamp = 13.0;
  owner.OnLocationUpdate(fix);
  tasks.Drain();
  assert(times.size() == 1 && times.back() == 13.0);

  fix.m_timestamp = 14.0;
  owner.OnLocationUpdate(fix);
  tasks.Step();
  owner.Enable(false);
  fix.m_timestamp = 15.0;
  owner.OnLocationUpdate(fix);
  tasks.Drain();
  assert(times.size() == 2 && times.back() == 15.0);

  // Gapped fixes do not extrapolate or start a periodic idle job.
  owner.Enable(true);
  fix.m_timestamp = 25.0;
  owner.OnLocationUpdate(fix);
  tasks.Drain();
  assert(times.size() == 3 && times.back() == 25.0);

  // Disabling prediction between delivery of the real fix and the first tick
  // must preserve the real fix and discard any pending synthetic delivery.
  fix.m_timestamp = 26.0;
  owner.OnLocationUpdate(fix);
  tasks.Step();
  tasks.Step();
  tasks.Step();
  owner.Enable(false);
  tasks.Drain();
  assert(times.size() == 4 && times.back() == 26.0);

  // Active InCar guidance reads route progress on return from the real observation.
  // A final fix before a signal gap cannot depend on either task queue being drained.
  times.clear();
  fix.m_timestamp = 30.0;
  owner.OnLocationUpdate(fix, true);
  assert(times == std::vector<double>{30.0} && tasks.queue.empty());
  owner.Enable(true);
  fix.m_timestamp = 34.0;
  owner.OnLocationUpdate(fix, true);
  assert(times.size() == 2 && times.back() == 34.0);
  tasks.Drain();
  assert(times.size() == 2);
  auto const before = tasks.delays;
  fix.m_timestamp = 35.0;
  fix.m_longitude = 0.0002;
  owner.OnLocationUpdate(fix, true);
  assert(times.size() == 3 && times.back() == 35.0);
  tasks.Drain();
  assert(times.size() == 2 + ticks && tasks.delays == before + ticks - 1);
  for (size_t i = 0; i < ticks; ++i)
    assert(std::abs(times[2 + i] - (35.0 + i * 0.2)) < 1e-6);

  // Reset retires queued predictions but not the observation already delivered.
  times.clear();
  fix.m_timestamp = 36.0;
  fix.m_longitude = 0.0003;
  owner.OnLocationUpdate(fix, true);
  tasks.Step();
  owner.Reset();
  tasks.Drain();
  assert(times == std::vector<double>{36.0});
  owner.OnLocationUpdate({}, true);
  tasks.Drain();
  assert(times.size() == 1);

  // A route callback can reset or replace its generation. Never call it under the fix lock.
  size_t calls = 0;
  Extrapolator reentrant([&](location::GpsInfo const &) {
    ++calls;
    reentrant.Reset();
  });
  reentrant.Enable(true);
  reentrant.OnLocationUpdate(fix, true);
  tasks.Drain();
  assert(calls == 1);
}

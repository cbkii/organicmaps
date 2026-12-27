#pragma once

#include "platform/location.hpp"

#include <cstdint>
#include <functional>
#include <mutex>

namespace extrapolation
{
/// \brief Returns extrapolated position after |point2| in |timeAfterPoint2Ms|.
/// \note |timeAfterPoint2Ms| should be reasonably small (several seconds maximum).
location::GpsInfo LinearExtrapolation(location::GpsInfo const & gpsInfo1, location::GpsInfo const & gpsInfo2,
                                      uint64_t timeAfterPoint2Ms);

/// \returns true if linear extrapolation based on |info1| and |info2| should be done.
/// \param info1 location information about point gotten before last one.
/// \param info2 the latest location information.
bool AreCoordsGoodForExtrapolation(location::GpsInfo const & info1, location::GpsInfo const & info2);

/// \brief This class implements linear extrapolation based on methods LinearExtrapolation()
/// and AreCoordsGoodForExtrapolation(). The idea implemented in this class is
/// - OnLocationUpdate() should be called from gui thread when new data from gps is available.
/// - When OnLocationUpdate() was called twice so that AreCoordsGoodForExtrapolation()
///   returns true, extrapolation for this two location will be launched.
/// - Each provider update and Reset invalidate pending work, including queued GUI deliveries.
/// - Only a usable pair in extrapolation mode schedules any additional display ticks.
class Extrapolator
{
public:
  using ExtrapolatedLocationUpdateFn = std::function<void(location::GpsInfo const &)>;

  // |kMaxExtrapolationTimeMs| is time in milliseconds showing how long location will be
  // extrapolated after last location gotten from GPS.
  static uint64_t constexpr kMaxExtrapolationTimeMs = 2000;
  // |kExtrapolationPeriodMs| is time in milliseconds showing how often location will be
  // extrapolated. So if the last location was obtained from GPS at time X the next location
  // will be emulated by Extrapolator at time X + kExtrapolationPeriodMs.
  // Then X + 2 * kExtrapolationPeriodMs and so on till
  // X + n * kExtrapolationPeriodMs < kMaxExtrapolationTimeMs.
  static uint64_t constexpr kExtrapolationPeriodMs = 200;

  /// \param update is a function which is called with params according to extrapolated position.
  /// |update| will be called on gui thread.
  explicit Extrapolator(ExtrapolatedLocationUpdateFn const & update);
  // A GUI caller that immediately reads route guidance can request the real
  // observation inline. Predictions remain delayed and generation-fenced.
  void OnLocationUpdate(location::GpsInfo const & gpsInfo, bool deliverNow = false);
  // @TODO(bykoianko) Gyroscope information should be taken into account as well for calculation
  // extrapolated position.

  void Enable(bool enabled);
  void Reset();

private:
  void ExtrapolatedLocationUpdate(uint64_t generation, uint64_t elapsedMs, bool alreadyDelivered = false);

  bool m_isEnabled;
  std::mutex m_mutex;
  ExtrapolatedLocationUpdateFn m_extrapolatedLocationUpdate;
  location::GpsInfo m_lastGpsInfo;
  location::GpsInfo m_beforeLastGpsInfo;
  uint64_t m_generation = 0;
};
}  // namespace extrapolation

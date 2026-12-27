#include "drape_frontend/my_position_controller.hpp"
#include "drape_frontend/current_position_freshness.hpp"

#include "drape_frontend/animation/arrow_animation.hpp"
#include "drape_frontend/animation_system.hpp"
#include "drape_frontend/animation_utils.hpp"
#include "drape_frontend/drape_notifier.hpp"
#include "drape_frontend/my_position_driving_policy.hpp"
#include "drape_frontend/my_position_startup_policy.hpp"
#include "drape_frontend/user_event_stream.hpp"
#include "drape_frontend/visual_params.hpp"

#include "geometry/mercator.hpp"

#include "platform/measurement_utils.hpp"
#include "platform/settings.hpp"

#include "base/math.hpp"

#include <time.h>
#include <algorithm>
#include <array>
#include <chrono>
#include <string_view>

namespace df
{
namespace
{
int64_t PositionClockNanos()
{
#if defined(__ANDROID__)
  timespec now{};
  if (clock_gettime(CLOCK_BOOTTIME, &now) != 0)
    return -1;
  return static_cast<int64_t>(now.tv_sec) * 1000000000 + now.tv_nsec;
#else
  return static_cast<int64_t>(base::Timer::LocalTime() * 1.0e9);
#endif
}

int64_t constexpr kRecenterWaitNanos = 30'000'000'000;
double constexpr kRecenterMaxAccuracyMeters = 50.0;

bool IsUsableRecenterObservation(int64_t observedAt, int64_t now, double accuracy)
{
  return IsFreshPositionObservation(observedAt, now) && accuracy > 0.0 && accuracy <= kRecenterMaxAccuracyMeters;
}

int const kPositionRoutingOffsetY = 104;

// https://t.me/OrganicMapsRu/88317
double const kMinSpeedThresholdMps = 0.7;  // for the pedestrian mode 2.5 km/h
/// @todo Should depend on the _previous_ avg speed (say for the last 5 minutes).
/// Bigger for cars (up to 30 seconds is ok, IMO) and lower for pedestrians.
double const kGpsBearingLifetimeSec = 3.0;

double const kMaxTimeInBackgroundSec = 60.0 * 60 * 30;  // 30 hours before starting detecting position again
double const kMaxNotFollowRoutingTimeSec = 20.0;
double const kMaxUpdateLocationInvervalSec = 30.0;
double const kMaxBlockAutoZoomTimeSec = 10.0;

std::string_view constexpr kAutoStartLocationFollowAndRotate = "AutoStartLocationFollowAndRotate";

int const kZoomThreshold = 10;
int const kMaxScaleZoomLevel = 16;
int const kDefaultAutoZoom = 16;
double const kUnknownAutoZoom = -1.0;

inline int GetZoomLevel(ScreenBase const & screen)
{
  return static_cast<int>(df::GetZoomLevel(screen.GetScale()));
}

int GetZoomLevel(ScreenBase const & screen, m2::PointD const & position, double errorRadius)
{
  ScreenBase s = screen;
  m2::PointD const size(errorRadius, errorRadius);
  s.SetFromRect(
      m2::AnyRectD(position, ang::Angle<double>(screen.GetAngle()), m2::RectD(position - size, position + size)));
  return GetZoomLevel(s);
}

inline double GetVisualScale()
{
  return df::VisualParams::Instance().GetVisualScale();
}

// Calculate zoom value in meters per pixel.
double CalculateZoomBySpeed(double speedMpS, bool isPerspectiveAllowed)
{
  using TSpeedScale = std::pair<double, double>;
  static std::array<TSpeedScale, 6> const scales3d = {{
      {20.0, 0.25},
      {40.0, 0.75},
      {60.0, 1.50},
      {75.0, 2.50},
      {85.0, 3.75},
      {95.0, 6.00},
  }};

  static std::array<TSpeedScale, 6> const scales2d = {{
      {20.0, 0.70},
      {40.0, 1.25},
      {60.0, 2.25},
      {75.0, 3.00},
      {85.0, 3.75},
      {95.0, 6.00},
  }};

  std::array<TSpeedScale, 6> const & scales = isPerspectiveAllowed ? scales3d : scales2d;

  double constexpr kDefaultSpeedKmpH = 80.0;
  double const speedKmpH = speedMpS >= 0 ? measurement_utils::MpsToKmph(speedMpS) : kDefaultSpeedKmpH;

  size_t i = 0;
  for (size_t sz = scales.size(); i < sz; ++i)
    if (scales[i].first >= speedKmpH)
      break;

  double const vs = GetVisualScale();

  if (i == 0)
    return scales.front().second / vs;
  if (i == scales.size())
    return scales.back().second / vs;

  double const minSpeed = scales[i - 1].first;
  double const maxSpeed = scales[i].first;
  double const k = (speedKmpH - minSpeed) / (maxSpeed - minSpeed);

  double const minScale = scales[i - 1].second;
  double const maxScale = scales[i].second;
  double const zoom = minScale + k * (maxScale - minScale);

  return zoom / vs;
}

void ResetNotification(uint64_t & notifyId)
{
  notifyId = DrapeNotifier::kInvalidId;
}

bool IsModeChangeViewport(location::EMyPositionMode mode)
{
  return mode == location::Follow || mode == location::FollowAndRotate;
}
}  // namespace

MyPositionController::MyPositionController(Params && params, ref_ptr<DrapeNotifier> notifier)
  : m_notifier(notifier)
  , m_modeChangeCallback(std::move(params.m_myPositionModeCallback))
  , m_hints(params.m_hints)
  , m_isInRouting(params.m_isRoutingActive)
  , m_needBlockAnimation(false)
  , m_wasRotationInScaling(false)
  , m_errorRadius(0.0)
  , m_horizontalAccuracy(0.0)
  , m_position(m2::PointD::Zero())
  , m_drawDirection(0.0)
  , m_oldPosition(m2::PointD::Zero())
  , m_oldDrawDirection(0.0)
  , m_enablePerspectiveInRouting(false)
  , m_enableAutoZoomInRouting(params.m_isAutozoomEnabled)
  , m_autoScale2d(GetScreenScale(kDefaultAutoZoom))
  , m_autoScale3d(m_autoScale2d)
  , m_lastGPSBearingTimer(false)
  , m_lastLocationTimestamp(0.0)
  , m_positionRoutingOffsetY(kPositionRoutingOffsetY * GetVisualScale())
  , m_isDirtyViewport(false)
  , m_isDirtyAutoZoom(false)
  , m_isPendingAnimation(false)
  , m_isPositionAssigned(false)
  , m_isDirectionAssigned(false)
  , m_isCompassAvailable(false)
  , m_positionIsObsolete(false)
  , m_needBlockAutoZoom(false)
  , m_routingNotFollowNotifyId(DrapeNotifier::kInvalidId)
  , m_blockAutoZoomNotifyId(DrapeNotifier::kInvalidId)
  , m_updateLocationNotifyId(DrapeNotifier::kInvalidId)
{
  bool autoStartFollowAndRotate = false;
  (void)settings::Get(kAutoStartLocationFollowAndRotate, autoStartFollowAndRotate);
  auto const startupModes = ResolveMyPositionStartupModes(
      autoStartFollowAndRotate, m_hints.m_isLaunchByDeepLink, m_hints.m_isFirstLaunch,
      params.m_timeInBackground >= kMaxTimeInBackgroundSec, m_isInRouting, params.m_initMode);
  m_mode = startupModes.m_mode;
  m_desiredInitMode = startupModes.m_desiredMode;

  if (m_modeChangeCallback)
    m_modeChangeCallback(m_mode, m_isInRouting);
}

void MyPositionController::UpdatePosition()
{
  UpdateViewport(kDoNotChangeZoom);
}

void MyPositionController::OnUpdateScreen(ScreenBase const & screen)
{
  m_pixelRect = screen.PixelRectIn3d();
  if (m_visiblePixelRect.IsEmptyInterior())
    SetVisibleViewport(m_pixelRect);
}

void MyPositionController::SetVisibleViewport(m2::RectD const & rect)
{
  m_visiblePixelRect = rect;
}

void MyPositionController::SetListener(ref_ptr<MyPositionController::Listener> listener)
{
  m_listener = listener;
}

m2::PointD const & MyPositionController::Position() const
{
  return m_position;
}

double MyPositionController::GetErrorRadius() const
{
  return m_errorRadius;
}

double MyPositionController::GetHorizontalAccuracy() const
{
  return m_horizontalAccuracy;
}

bool MyPositionController::IsModeChangeViewport() const
{
  return df::IsModeChangeViewport(m_mode);
}

bool MyPositionController::IsModeHasPosition() const
{
  return m_mode != location::PendingPosition && m_mode != location::NotFollowNoPosition;
}

bool MyPositionController::IsNavigationStyleCameraActive() const
{
  return driving_policy::IsNavigationStyleCameraActive(m_isInRouting, m_isDrivingView);
}

void MyPositionController::DragStarted()
{
  m_recenterDeadlineNanos = 0;
  m_needBlockAnimation = true;
}

void MyPositionController::DragEnded(m2::PointD const & distance)
{
  float const kBindingDistance = 0.1f;
  m_needBlockAnimation = false;
  if (distance.Length() > kBindingDistance * std::min(m_pixelRect.SizeX(), m_pixelRect.SizeY()))
    StopLocationFollow();

  UpdateViewport(kDoNotChangeZoom);
}

void MyPositionController::ScaleStarted()
{
  m_needBlockAnimation = true;
  ResetBlockAutoZoomTimer();
}

void MyPositionController::ScaleEnded()
{
  m_needBlockAnimation = false;
  ResetBlockAutoZoomTimer();
  if (m_wasRotationInScaling)
  {
    m_wasRotationInScaling = false;
    StopLocationFollow();
  }

  UpdateViewport(kDoNotChangeZoom);
}

void MyPositionController::Rotated()
{
  if (m_mode == location::FollowAndRotate)
    m_wasRotationInScaling = true;
}

void MyPositionController::Scrolled(m2::PointD const & distance)
{
  if (m_mode == location::PendingPosition)
    return;

  if (distance.Length() > 0)
    StopLocationFollow();

  UpdateViewport(kDoNotChangeZoom);
}

void MyPositionController::ResetRoutingNotFollowTimer(bool blockTimer)
{
  if (driving_policy::ShouldAutoReturn(m_isInRouting, m_isDrivingView, m_autoReturnDrivingView))
  {
    m_routingNotFollowTimer.Reset();
    m_blockRoutingNotFollowTimer = blockTimer;
    ResetNotification(m_routingNotFollowNotifyId);
  }
  else
  {
    m_blockRoutingNotFollowTimer = false;
    ResetNotification(m_routingNotFollowNotifyId);
  }
}

void MyPositionController::ResetBlockAutoZoomTimer()
{
  bool const autoZoomActive = (m_isInRouting && m_enableAutoZoomInRouting) || (!m_isInRouting && m_isDrivingView);
  if (autoZoomActive)
  {
    m_needBlockAutoZoom = true;
    m_blockAutoZoomTimer.Reset();
    ResetNotification(m_blockAutoZoomNotifyId);
  }
  else
  {
    m_needBlockAutoZoom = false;
    ResetNotification(m_blockAutoZoomNotifyId);
  }
}

void MyPositionController::CorrectScalePoint(m2::PointD & pt) const
{
  if (IsModeChangeViewport())
    pt = GetRotationPixelCenter();
}

void MyPositionController::CorrectScalePoint(m2::PointD & pt1, m2::PointD & pt2) const
{
  if (IsModeChangeViewport())
  {
    m2::PointD const oldPt1(pt1);
    pt1 = GetRotationPixelCenter();
    pt2 = pt2 - oldPt1 + pt1;
  }
}

void MyPositionController::CorrectGlobalScalePoint(m2::PointD & pt) const
{
  if (IsModeChangeViewport())
    pt = m_position;
}

void MyPositionController::SetRenderShape(ref_ptr<dp::GraphicsContext> context, ref_ptr<dp::TextureManager> texMng,
                                          drape_ptr<MyPosition> && shape, Arrow3d::PreloadedData && preloadedData)
{
  m_shape = std::move(shape);
  if (!m_shape->InitArrow(context, texMng, std::move(preloadedData)))
  {
    m_shape.reset();
    LOG(LERROR, ("Invalid Arrow3D mesh."));
  }
}

void MyPositionController::ResetRenderShape()
{
  m_shape.reset();
}

bool MyPositionController::RecenterPreservingMode()
{
  int64_t const now = PositionClockNanos();
  if (TryRecenterPosition(now))
    return true;

  // Coalesce taps while one request is waiting; only its first tap asks Android to acquire location.
  if (now > 0 && m_recenterDeadlineNanos > now)
    return true;
  if (now > 0)
    m_recenterDeadlineNanos = now + kRecenterWaitNanos;
  return false;
}

bool MyPositionController::TryRecenterPosition(int64_t now)
{
  if (!m_listener || !m_isPositionAssigned || m_positionIsObsolete ||
      !IsUsableRecenterObservation(m_lastRecenterObservationNanos, now, m_horizontalAccuracy))
    return false;

  m_recenterDeadlineNanos = 0;
  // Explicit recenter uses the latest accepted marker position, including a fix held to reduce stationary jitter.
  if (m_hasLastHeldDrivingPosition)
  {
    m_position = m_lastHeldDrivingPosition;
    m_hasLastHeldDrivingPosition = false;
    m_listener->PositionChanged(Position(), IsModeHasPosition());
  }
  // Discard a follow/auto-zoom update generated by the same fix. Normal tracking resumes on subsequent fixes.
  m_isDirtyViewport = false;
  m_isDirtyAutoZoom = false;
  m_isPendingAnimation = false;
  m_animCreator = nullptr;
  m_listener->RecenterPosition(m_position);
  return true;
}

void MyPositionController::NextMode(ScreenBase const & screen)
{
  m_recenterDeadlineNanos = 0;
  if (IsWaitingForLocation())
  {
    m_desiredInitMode = location::Follow;
    ChangeMode(location::NotFollowNoPosition);
    return;
  }

  if (m_mode == location::NotFollowNoPosition)
  {
    ChangeMode(location::PendingPosition);

    if (!m_isPositionAssigned)
      m_desiredInitMode = location::Follow;
    return;
  }

  int const currentZoom = GetZoomLevel(screen);
  int preferredZoomLevel = kDoNotChangeZoom;
  if (currentZoom < kZoomThreshold)
    preferredZoomLevel = std::min(GetZoomLevel(screen, m_position, m_errorRadius), kMaxScaleZoomLevel);

  if (m_mode == location::NotFollow)
  {
    ChangeMode(IsNavigationStyleCameraActive() ? location::FollowAndRotate : location::Follow);
    UpdateViewport(preferredZoomLevel);
    return;
  }

  if (m_mode == location::Follow)
  {
    if (IsRotationAvailable() || IsNavigationStyleCameraActive())
    {
      ChangeMode(location::FollowAndRotate);
      UpdateViewport(preferredZoomLevel);
    }
    return;
  }

  if (m_mode == location::FollowAndRotate)
  {
    if (IsNavigationStyleCameraActive() && screen.isPerspective())
      preferredZoomLevel = static_cast<int>(GetZoomLevel(ScreenBase::GetStartPerspectiveScale() * 1.1));
    ChangeMode(location::Follow);
    ChangeModelView(m_position, 0.0, m_visiblePixelRect.Center(), preferredZoomLevel);
  }
}

void MyPositionController::OnLocationUpdate(location::GpsInfo const & info, bool isNavigable, ScreenBase const & screen)
{
#if defined(__ANDROID__)
  int64_t const observationNanos =
      static_cast<int64_t>((info.HasMonotonicTimestamp() ? info.m_monotonicTimestamp : 0.0) * 1.0e9);
#else
  int64_t const observationNanos = static_cast<int64_t>(info.m_timestamp * 1.0e9);
#endif
  // Reject out-of-order provider/display events before replacing either a held point or
  // its freshness/accuracy. Equal timestamps are legitimate extrapolated display ticks.
  if (observationNanos > 0 && m_lastRecenterObservationNanos > observationNanos)
    return;

  m2::PointD const newPosition = mercator::FromLatLon(info.m_latitude, info.m_longitude);
  double const displacementMeters = m_isPositionAssigned ? mercator::DistanceOnEarth(m_position, newPosition) : 0.0;
  m2::RectD const rect = mercator::MetersToXY(info.m_longitude, info.m_latitude, info.m_horizontalAccuracy);
  m_errorRadius = rect.SizeX() * 0.5;
  m_horizontalAccuracy = info.m_horizontalAccuracy;

  if (info.m_speed > 0.0)
  {
    double const mercatorPerMeter = m_errorRadius / info.m_horizontalAccuracy;
    m_autoScale2d = mercatorPerMeter * CalculateZoomBySpeed(info.m_speed, false /* isPerspectiveAllowed */);
    m_autoScale3d = mercatorPerMeter * CalculateZoomBySpeed(info.m_speed, true /* isPerspectiveAllowed */);
  }
  else
  {
    m_autoScale2d = m_autoScale3d = kUnknownAutoZoom;
  }

  // LoseLocation keeps the last coordinates for display continuity. A nearby
  // first fix must still restore the mode and publish a visible position.
  bool const stale = m_positionIsObsolete || (m_lastRecenterObservationNanos > 0 &&
                                              observationNanos - m_lastRecenterObservationNanos >=
                                                  static_cast<int64_t>(kMaxUpdateLocationInvervalSec * 1.0e9));
  if (!stale && IsModeHasPosition() &&
      driving_policy::ShouldHoldFreeDrivingCamera(m_isInRouting, m_isDrivingView, m_isPositionAssigned, info.HasSpeed(),
                                                  info.m_speed, displacementMeters, info.m_horizontalAccuracy))
  {
    // Keep position jitter out of the camera, but accuracy and zoom belong to the latest
    // accepted fix, including when recenter/route start consumes the held position.
    m_lastHeldDrivingPosition = newPosition;
    m_hasLastHeldDrivingPosition = true;
    RefreshLocationFreshness(info);
    return;
  }

  m_hasLastHeldDrivingPosition = false;
  m2::PointD const oldPos = GetDrawablePosition();
  double const oldAzimut = GetDrawableAzimut();
  m_position = newPosition;

  bool const isMovingFast = info.HasSpeed() && info.m_speed > kMinSpeedThresholdMps;
  bool const glueArrowInRouting = isNavigable && m_isArrowGluedInRouting;
  bool const isReliableFreeDrivingCourse = HasReliableDrivingCourse(info);

  if ((!m_isCompassAvailable || glueArrowInRouting || isMovingFast || isReliableFreeDrivingCourse) &&
      info.HasBearing() && (!m_isDrivingView || m_isInRouting || isReliableFreeDrivingCourse))
  {
    SetDirection(math::DegToRad(info.m_bearing));
    m_lastGPSBearingTimer.Reset();
  }

  if (m_isPositionAssigned && (!AlmostCurrentPosition(oldPos) || !AlmostCurrentAzimut(oldAzimut)))
  {
    CreateAnim(oldPos, oldAzimut, screen);
    m_isDirtyViewport = true;
  }

  m_positionIsObsolete = false;

  int64_t const now = m_recenterDeadlineNanos != 0 ? PositionClockNanos() : 0;
  // Location availability may settle the mode while the pending request owns the first camera move.
  bool const recenterOnThisFix = now > 0 && m_recenterDeadlineNanos > now &&
                                 IsUsableRecenterObservation(observationNanos, now, m_horizontalAccuracy);
  if (!m_isPositionAssigned)
  {
    location::EMyPositionMode newMode = m_desiredInitMode;
    ChangeMode(newMode);

    if (!recenterOnThisFix && (m_isDrivingView || !m_hints.m_isFirstLaunch ||
                               !AnimationSystem::Instance().AnimationExists(Animation::Object::MapPlane)))
    {
      if (m_mode == location::Follow)
      {
        ChangeModelView(m_position, kDoNotChangeZoom);
      }
      else if (m_mode == location::FollowAndRotate)
      {
        // Acquire the driving scale in the same follow event as the first position/bearing.
        if (m_isDrivingView && !m_isInRouting && !m_needBlockAutoZoom)
          ChangeModelView(m_autoScale3d > 0.0 ? m_autoScale3d : GetScreenScale(kDefaultAutoZoom), m_position,
                          m_isDirectionAssigned ? m_drawDirection : 0.0, GetRoutingRotationPixelCenter());
        else
          ChangeModelView(
              m_position, m_drawDirection,
              IsNavigationStyleCameraActive() ? GetRoutingRotationPixelCenter() : m_visiblePixelRect.Center(),
              kDoNotChangeZoom);
      }
    }
  }
  else if (m_mode == location::PendingPosition)
  {
    if (IsNavigationStyleCameraActive())
    {
      ChangeMode(location::FollowAndRotate);
      if (!recenterOnThisFix && m_isDrivingView && !m_isInRouting && !m_needBlockAutoZoom)
        ChangeModelView(m_autoScale3d > 0.0 ? m_autoScale3d : GetScreenScale(kDefaultAutoZoom), m_position,
                        m_isDirectionAssigned ? m_drawDirection : 0.0, GetRoutingRotationPixelCenter());
      else if (!recenterOnThisFix)
        UpdateViewport(kMaxScaleZoomLevel);
    }
    else
    {
      ChangeMode(location::Follow);
      if (!recenterOnThisFix && m_hints.m_isFirstLaunch)
      {
        if (!AnimationSystem::Instance().AnimationExists(Animation::Object::MapPlane))
          ChangeModelView(m_position, kDoNotChangeZoom);
      }
      else if (!recenterOnThisFix && GetZoomLevel(screen, m_position, m_errorRadius) <= kMaxScaleZoomLevel)
      {
        m2::PointD const size(m_errorRadius, m_errorRadius);
        ChangeModelView(m2::RectD(m_position - size, m_position + size));
      }
      else if (!recenterOnThisFix)
      {
        ChangeModelView(m_position, kMaxScaleZoomLevel);
      }
    }
  }
  else if (m_mode == location::NotFollowNoPosition)
  {
    if (IsNavigationStyleCameraActive())
    {
      ChangeMode(location::FollowAndRotate);
      if (!recenterOnThisFix && m_isDrivingView && !m_isInRouting && !m_needBlockAutoZoom)
        ChangeModelView(m_autoScale3d > 0.0 ? m_autoScale3d : GetScreenScale(kDefaultAutoZoom), m_position,
                        m_isDirectionAssigned ? m_drawDirection : 0.0, GetRoutingRotationPixelCenter());
      else if (!recenterOnThisFix)
        UpdateViewport(kMaxScaleZoomLevel);
    }
    else
    {
      ChangeMode(location::NotFollow);
    }
  }

  m_isPositionAssigned = true;

  if (m_listener != nullptr)
    m_listener->PositionChanged(Position(), IsModeHasPosition());

  RefreshLocationFreshness(info);
}

void MyPositionController::RefreshLocationFreshness(location::GpsInfo const & info)
{
  m_positionIsObsolete = false;
#if defined(__ANDROID__)
  m_lastRecenterObservationNanos =
      static_cast<int64_t>((info.HasMonotonicTimestamp() ? info.m_monotonicTimestamp : 0.0) * 1.0e9);
#else
  m_lastRecenterObservationNanos = static_cast<int64_t>(info.m_timestamp * 1.0e9);
#endif
  if (fabs(m_lastLocationTimestamp - info.m_timestamp) > 1.0E-5)
  {
    m_lastLocationTimestamp = info.m_timestamp;
    m_updateLocationTimer.Reset();
  }
  if (m_recenterDeadlineNanos != 0)
  {
    int64_t const now = PositionClockNanos();
    if (now <= 0 || now >= m_recenterDeadlineNanos)
      m_recenterDeadlineNanos = 0;
    else
      TryRecenterPosition(now);
  }
}

bool MyPositionController::HasReliableDrivingCourse(location::GpsInfo const & info) const
{
  if (!driving_policy::HasReliableDrivingCourse(m_isInRouting, m_isDrivingView, info.HasSpeed(), info.m_speed,
                                                info.HasBearing(), info.m_bearing, info.m_speedAccuracy,
                                                info.m_bearingAccuracy))
    return false;
#if defined(__ANDROID__)
  double const timestamp = info.HasMonotonicTimestamp() ? info.m_monotonicTimestamp : 0.0;
#else
  double const timestamp = info.m_timestamp;
#endif
  if (!driving_policy::IsFiniteCourseValue(timestamp) || timestamp <= 0.0 || timestamp > 9.0e9)
    return false;
  int64_t const observed = static_cast<int64_t>(timestamp * 1.0e9);
  return IsFreshPositionObservation(observed, PositionClockNanos()) && observed > m_lastRecenterObservationNanos;
}

bool MyPositionController::NeedsDrivingCameraReacquisition(location::GpsInfo const & info) const
{
  if (!m_isPositionAssigned || IsInRouting() ||
      !driving_policy::ShouldUseAutoZoom(m_mode, false, m_isDrivingView, false, m_needBlockAutoZoom))
    return false;
  // Subscription repair deliberately preserves mode and position. Detect stale native evidence
  // before the new accepted fix refreshes it, including suspend/wake without rendered frames.
#if defined(__ANDROID__)
  int64_t const observed =
      static_cast<int64_t>((info.HasMonotonicTimestamp() ? info.m_monotonicTimestamp : 0.0) * 1.0e9);
#else
  int64_t const observed = static_cast<int64_t>(info.m_timestamp * 1.0e9);
#endif
  int64_t const now = PositionClockNanos();
  if (!IsFreshPositionObservation(observed, now) || observed <= m_lastRecenterObservationNanos)
    return false;
  return m_positionIsObsolete ||
         (m_lastRecenterObservationNanos > 0 && now >= m_lastRecenterObservationNanos &&
          now - m_lastRecenterObservationNanos >= static_cast<int64_t>(kMaxUpdateLocationInvervalSec * 1.0e9));
}

void MyPositionController::LoseLocation()
{
  m_lastRecenterObservationNanos = 0;
  if (m_mode == location::NotFollowNoPosition)
    return;
  else if (m_mode == location::Follow || m_mode == location::FollowAndRotate)
    ChangeMode(location::PendingPosition);
  else
    ChangeMode(location::NotFollowNoPosition);

  if (m_listener != nullptr)
    m_listener->PositionChanged(Position(), false /* hasPosition */);
}

void MyPositionController::OnCompassUpdate(location::CompassInfo const & info, ScreenBase const & screen)
{
  m_isCompassAvailable = true;

  if (m_isDrivingView && !m_isInRouting)
    return;

  if (m_isArrowGluedInRouting && IsInRouting())
    return;

  if (m_lastGPSBearingTimer.ElapsedSeconds() < kGpsBearingLifetimeSec)
    return;

  double const oldAzimut = GetDrawableAzimut();

  SetDirection(info.m_bearing);

  if (m_isPositionAssigned && m_mode == location::FollowAndRotate && !AlmostCurrentAzimut(oldAzimut))
  {
    CreateAnim(GetDrawablePosition(), oldAzimut, screen);
    m_isDirtyViewport = true;
  }
}

bool MyPositionController::UpdateViewportWithAutoZoom()
{
  bool const useAutoZoom = driving_policy::ShouldUseAutoZoom(m_mode, m_isInRouting, m_isDrivingView,
                                                             m_enableAutoZoomInRouting, m_needBlockAutoZoom);
  if (!useAutoZoom)
    return false;

  bool const usePerspectiveScale = m_isInRouting ? m_enablePerspectiveInRouting : m_isDrivingView;
  double const autoScale = usePerspectiveScale ? m_autoScale3d : m_autoScale2d;
  if (autoScale <= 0.0)
    return false;

  ChangeModelView(autoScale, m_position, m_drawDirection, GetRoutingRotationPixelCenter());
  return true;
}

void MyPositionController::Render(ref_ptr<dp::GraphicsContext> context, ref_ptr<gpu::ProgramManager> mng,
                                  ScreenBase const & screen, int zoomLevel, FrameValues const & frameValues)
{
  CheckNotFollowRouting();

  if (m_shape != nullptr && IsModeHasPosition())
  {
    CheckBlockAutoZoom();
    CheckUpdateLocation();

    if ((m_isDirtyViewport || m_isDirtyAutoZoom) && !m_needBlockAnimation)
    {
      if (!UpdateViewportWithAutoZoom() && m_isDirtyViewport)
        UpdateViewport(kDoNotChangeZoom);
      m_isDirtyViewport = false;
      m_isDirtyAutoZoom = false;
    }

    if (!IsModeChangeViewport())
      m_isPendingAnimation = false;

    m_shape->SetPositionObsolete(m_positionIsObsolete);
    m_shape->SetPosition(m2::PointF(GetDrawablePosition()));
    m_shape->SetAzimuth(static_cast<float>(GetDrawableAzimut()));
    m_shape->SetIsValidAzimuth(IsRotationAvailable());
    m_shape->SetAccuracy(static_cast<float>(m_errorRadius));
    m_shape->SetRoutingMode(IsInRouting());

    if (!m_hints.m_screenshotMode)
    {
      m_shape->RenderAccuracy(context, mng, screen, zoomLevel, frameValues);
      m_shape->RenderMyPosition(context, mng, screen, zoomLevel, frameValues);
    }
  }
}

bool MyPositionController::IsRouteFollowingActive() const
{
  return IsInRouting() && m_mode == location::FollowAndRotate;
}

bool MyPositionController::AlmostCurrentPosition(m2::PointD const & pos) const
{
  double constexpr kPositionEqualityDelta = 1e-5;
  return pos.EqualDxDy(m_position, kPositionEqualityDelta);
}

bool MyPositionController::AlmostCurrentAzimut(double azimut) const
{
  double constexpr kDirectionEqualityDelta = 1e-3;
  return AlmostEqualAbs(azimut, m_drawDirection, kDirectionEqualityDelta);
}

void MyPositionController::SetDirection(double bearing)
{
  m_drawDirection = bearing;
  m_isDirectionAssigned = true;
}

void MyPositionController::ChangeMode(location::EMyPositionMode newMode)
{
  // Entering free-driving follow is not a user zoom gesture; do not impose its 10-second cooldown.
  if (m_isInRouting && (m_mode != newMode) && (newMode == location::FollowAndRotate))
    ResetBlockAutoZoomTimer();

  m_mode = newMode;
  if (m_modeChangeCallback)
    m_modeChangeCallback(m_mode, m_isInRouting);
}

bool MyPositionController::IsWaitingForLocation() const
{
  if (m_mode == location::NotFollowNoPosition)
    return false;

  if (!m_isPositionAssigned)
    return true;

  return m_mode == location::PendingPosition;
}

void MyPositionController::StopLocationFollow()
{
  m_recenterDeadlineNanos = 0;
  if (m_mode == location::Follow || m_mode == location::FollowAndRotate)
    ChangeMode(location::NotFollow);
  m_desiredInitMode = location::NotFollow;

  ResetRoutingNotFollowTimer();
}

void MyPositionController::OnEnterForeground(double backgroundTime)
{
  if (backgroundTime >= kMaxTimeInBackgroundSec)
  {
    if (m_mode == location::NotFollow)
    {
      ChangeMode(IsNavigationStyleCameraActive() ? location::FollowAndRotate : location::Follow);
      UpdateViewport(kDoNotChangeZoom);
    }
    else if (m_mode == location::NotFollowNoPosition)
    {
      ChangeMode(location::PendingPosition);
    }
  }
}

void MyPositionController::OnEnterBackground() {}

void MyPositionController::OnCompassTapped()
{
  if (m_mode == location::FollowAndRotate)
  {
    ChangeMode(location::Follow);
    ChangeModelView(m_position, 0.0, m_visiblePixelRect.Center(), kDoNotChangeZoom);
  }
  else
  {
    ChangeModelView(0.0);
  }
}

void MyPositionController::ChangeModelView(m2::PointD const & center, int zoomLevel)
{
  if (m_listener)
    m_listener->ChangeModelView(center, zoomLevel, m_animCreator);
  m_animCreator = nullptr;
}

void MyPositionController::ChangeModelView(double azimuth)
{
  if (m_listener)
    m_listener->ChangeModelView(azimuth, m_animCreator);
  m_animCreator = nullptr;
}

void MyPositionController::ChangeModelView(m2::RectD const & rect)
{
  if (m_listener)
    m_listener->ChangeModelView(rect, m_animCreator);
  m_animCreator = nullptr;
}

void MyPositionController::ChangeModelView(m2::PointD const & userPos, double azimuth, m2::PointD const & pxZero,
                                           int zoomLevel, Animation::TAction const & onFinishAction)
{
  if (m_listener)
    m_listener->ChangeModelView(userPos, azimuth, pxZero, zoomLevel, onFinishAction, m_animCreator);
  m_animCreator = nullptr;
}

void MyPositionController::ChangeModelView(double autoScale, m2::PointD const & userPos, double azimuth,
                                           m2::PointD const & pxZero)
{
  if (m_listener)
    m_listener->ChangeModelView(autoScale, userPos, azimuth, pxZero, m_animCreator);
  m_animCreator = nullptr;
}

void MyPositionController::UpdateViewport(int zoomLevel)
{
  if (IsWaitingForLocation())
    return;

  if (m_mode == location::Follow)
  {
    ChangeModelView(m_position, zoomLevel);
  }
  else if (m_mode == location::FollowAndRotate)
  {
    ChangeModelView(m_position, m_drawDirection,
                    IsNavigationStyleCameraActive() ? GetRoutingRotationPixelCenter() : m_visiblePixelRect.Center(),
                    zoomLevel);
  }
}

m2::PointD MyPositionController::GetRotationPixelCenter() const
{
  if (m_mode == location::Follow)
    return m_visiblePixelRect.Center();

  if (m_mode == location::FollowAndRotate)
    return IsNavigationStyleCameraActive() ? GetRoutingRotationPixelCenter() : m_visiblePixelRect.Center();

  return m2::PointD::Zero();
}

m2::PointD MyPositionController::GetRoutingRotationPixelCenter() const
{
  return {m_visiblePixelRect.Center().x, m_visiblePixelRect.maxY() - m_positionRoutingOffsetY};
}

void MyPositionController::UpdateRoutingOffsetY(bool useDefault, int offsetY)
{
  double const vs = GetVisualScale();
  m_positionRoutingOffsetY = useDefault ? kPositionRoutingOffsetY * vs : offsetY + Arrow3d::GetMaxBottomSize() * vs;
}

m2::PointD MyPositionController::GetDrawablePosition()
{
  m2::PointD position;
  if (AnimationSystem::Instance().GetArrowPosition(position))
  {
    m_isPendingAnimation = false;
    return position;
  }

  if (m_isPendingAnimation)
    return m_oldPosition;

  return m_position;
}

double MyPositionController::GetDrawableAzimut()
{
  double angle;
  if (AnimationSystem::Instance().GetArrowAngle(angle))
  {
    m_isPendingAnimation = false;
    return angle;
  }

  if (m_isPendingAnimation)
    return m_oldDrawDirection;

  return m_drawDirection;
}

void MyPositionController::CreateAnim(m2::PointD const & oldPos, double oldAzimut, ScreenBase const & screen)
{
  double const moveDuration = PositionInterpolator::GetMoveDuration(oldPos, m_position, screen);
  double const rotateDuration = AngleInterpolator::GetRotateDuration(oldAzimut, m_drawDirection);
  if (df::IsAnimationAllowed(std::max(moveDuration, rotateDuration), screen))
  {
    if (IsModeChangeViewport())
    {
      m_animCreator = [this, moveDuration](ref_ptr<Animation> syncAnim) -> drape_ptr<Animation>
      {
        drape_ptr<Animation> anim = make_unique_dp<ArrowAnimation>(
            GetDrawablePosition(), m_position, syncAnim == nullptr ? moveDuration : syncAnim->GetDuration(),
            GetDrawableAzimut(), m_drawDirection);
        if (syncAnim != nullptr)
        {
          anim->SetMaxDuration(syncAnim->GetMaxDuration());
          anim->SetMinDuration(syncAnim->GetMinDuration());
        }
        return anim;
      };
      m_oldPosition = oldPos;
      m_oldDrawDirection = oldAzimut;
      m_isPendingAnimation = true;
    }
    else
    {
      AnimationSystem::Instance().CombineAnimation(
          make_unique_dp<ArrowAnimation>(oldPos, m_position, moveDuration, oldAzimut, m_drawDirection));
    }
  }
}

void MyPositionController::EnablePerspectiveInRouting(bool enablePerspective)
{
  m_enablePerspectiveInRouting = enablePerspective;
}

void MyPositionController::EnableAutoZoomInRouting(bool enableAutoZoom)
{
  m_enableAutoZoomInRouting = enableAutoZoom;
  ResetBlockAutoZoomTimer();
}

void MyPositionController::SetDrivingView(bool enabled, bool autoReturn, bool recenter)
{
  if (recenter)
    m_recenterDeadlineNanos = 0;
  bool const wasDrivingView = m_isDrivingView;
  if (enabled && !wasDrivingView)
  {
    m_preDrivingViewDesiredInitMode = m_desiredInitMode;
    m_hasPreDrivingViewDesiredInitMode = true;
  }
  else if (!enabled && wasDrivingView && m_hasPreDrivingViewDesiredInitMode)
  {
    m_desiredInitMode = m_preDrivingViewDesiredInitMode;
    m_hasPreDrivingViewDesiredInitMode = false;
  }

  m_isDrivingView = enabled;
  m_autoReturnDrivingView = autoReturn;

  if (m_isInRouting)
    return;

  ResetNotification(m_routingNotFollowNotifyId);
  if (!enabled)
  {
    ResetNotification(m_blockAutoZoomNotifyId);
    m_needBlockAutoZoom = false;
  }

  if (!enabled)
  {
    if (m_hasLastHeldDrivingPosition)
    {
      m_position = m_lastHeldDrivingPosition;
      m_hasLastHeldDrivingPosition = false;
      if (m_listener != nullptr)
        m_listener->PositionChanged(Position(), IsModeHasPosition());
    }
    if (recenter && m_isPositionAssigned)
    {
      ChangeMode(location::FollowAndRotate);
      ChangeModelView(m_position, m_drawDirection, m_visiblePixelRect.Center(), kDoNotChangeZoom);
    }
    return;
  }

  m_desiredInitMode = location::FollowAndRotate;
  if (!m_isPositionAssigned)
  {
    if (m_mode == location::NotFollowNoPosition)
      ChangeMode(location::PendingPosition);
    return;
  }

  if (recenter || m_mode != location::FollowAndRotate)
  {
    ChangeMode(location::FollowAndRotate);
    if (!wasDrivingView && !m_needBlockAutoZoom)
      ChangeModelView(m_autoScale3d > 0.0 ? m_autoScale3d : GetScreenScale(kDefaultAutoZoom), m_position,
                      m_isDirectionAssigned ? m_drawDirection : 0.0, GetRoutingRotationPixelCenter());
    else
      ChangeModelView(m_position, m_isDirectionAssigned ? m_drawDirection : 0.0, GetRoutingRotationPixelCenter(),
                      kDoNotChangeZoom);
  }
  else
  {
    // The native startup mode may already be FollowAndRotate before Driving View takes ownership.
    if (!wasDrivingView && !m_needBlockAutoZoom)
      ChangeModelView(m_autoScale3d > 0.0 ? m_autoScale3d : GetScreenScale(kDefaultAutoZoom), m_position,
                      m_isDirectionAssigned ? m_drawDirection : 0.0, GetRoutingRotationPixelCenter());
    else
      UpdateViewport(kDoNotChangeZoom);
  }
  ResetRoutingNotFollowTimer();
}

void MyPositionController::ActivateRouting(int zoomLevel, bool enableAutoZoom, bool isArrowGlued)
{
  m_recenterDeadlineNanos = 0;
  if (!m_isInRouting)
  {
    if (m_hasLastHeldDrivingPosition)
    {
      m_position = m_lastHeldDrivingPosition;
      m_hasLastHeldDrivingPosition = false;
      if (m_listener != nullptr)
        m_listener->PositionChanged(Position(), IsModeHasPosition());
    }

    m_isInRouting = true;
    m_isArrowGluedInRouting = isArrowGlued;
    m_enableAutoZoomInRouting = enableAutoZoom;

    ChangeMode(location::FollowAndRotate);
    ChangeModelView(m_position, m_isDirectionAssigned ? m_drawDirection : 0.0, GetRoutingRotationPixelCenter(),
                    zoomLevel, [this](ref_ptr<Animation> anim) { UpdateViewport(kDoNotChangeZoom); });
    ResetRoutingNotFollowTimer();
  }
}

void MyPositionController::DeactivateRouting()
{
  if (!m_isInRouting)
    return;

  m_isInRouting = false;
  m_isArrowGluedInRouting = false;

  if (m_isDrivingView)
  {
    ChangeMode(location::FollowAndRotate);
    ChangeModelView(m_position, m_isDirectionAssigned ? m_drawDirection : 0.0, GetRoutingRotationPixelCenter(),
                    kDoNotChangeZoom);
    ResetRoutingNotFollowTimer();
    ResetBlockAutoZoomTimer();
    return;
  }

  m_isDirectionAssigned = m_isCompassAvailable && m_isDirectionAssigned;
  ChangeMode(location::Follow);
  ChangeModelView(m_position, 0.0, m_visiblePixelRect.Center(), kDoNotChangeZoom);
}

#define CHECK_ON_TIMEOUT(id, timeout, checkFunction)                                                               \
  if (id == DrapeNotifier::kInvalidId)                                                                             \
  {                                                                                                                \
    id = m_notifier->Notify(ThreadsCommutator::RenderThread, std::chrono::seconds(static_cast<uint32_t>(timeout)), \
                            false /* repeating */, [this](uint64_t notifyId)                                       \
    {                                                                                                              \
      if (notifyId != id)                                                                                          \
        return;                                                                                                    \
      checkFunction();                                                                                             \
      id = DrapeNotifier::kInvalidId;                                                                              \
    });                                                                                                            \
  }

void MyPositionController::CheckNotFollowRouting()
{
  if (!m_blockRoutingNotFollowTimer &&
      driving_policy::ShouldAutoReturn(m_isInRouting, m_isDrivingView, m_autoReturnDrivingView) &&
      m_mode == location::NotFollow)
  {
    CHECK_ON_TIMEOUT(m_routingNotFollowNotifyId, kMaxNotFollowRoutingTimeSec, CheckNotFollowRouting);
    if (m_routingNotFollowTimer.ElapsedSeconds() >= kMaxNotFollowRoutingTimeSec)
    {
      ChangeMode(location::FollowAndRotate);
      UpdateViewport(kDoNotChangeZoom);
    }
  }
}

void MyPositionController::CheckBlockAutoZoom()
{
  if (m_needBlockAutoZoom)
  {
    CHECK_ON_TIMEOUT(m_blockAutoZoomNotifyId, kMaxBlockAutoZoomTimeSec, CheckBlockAutoZoom);
    if (m_blockAutoZoomTimer.ElapsedSeconds() >= kMaxBlockAutoZoomTimeSec)
    {
      m_needBlockAutoZoom = false;
      m_isDirtyAutoZoom = true;
    }
  }
}

void MyPositionController::CheckUpdateLocation()
{
  if (m_positionIsObsolete || !IsModeHasPosition())
    return;
  double const remaining = kMaxUpdateLocationInvervalSec - m_updateLocationTimer.ElapsedSeconds();
  if (remaining <= 0.0)
  {
    m_positionIsObsolete = true;
    m_autoScale2d = m_autoScale3d = kUnknownAutoZoom;
    return;
  }

  // Invalidating a notification ID doesn't cancel its render-thread wakeup.
  // Keep one outstanding wake and check the age of the latest accepted fix then.
  if (m_updateLocationNotifyId == DrapeNotifier::kInvalidId)
  {
    auto const delay = std::chrono::ceil<std::chrono::milliseconds>(std::chrono::duration<double>(remaining));
    m_updateLocationNotifyId =
        m_notifier->Notify(ThreadsCommutator::RenderThread, delay, false /* repeating */, [this](uint64_t id)
    {
      if (id != m_updateLocationNotifyId)
        return;
      m_updateLocationNotifyId = DrapeNotifier::kInvalidId;
      CheckUpdateLocation();
    });
  }
}

#undef CHECK_ON_TIMEOUT
}  // namespace df

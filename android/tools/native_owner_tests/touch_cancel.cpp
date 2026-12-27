// Exercise production gesture dispatch and recognition without a renderer, clock or GPU.
#include <array>
#include <cassert>
#include <cstddef>
#include <iostream>

#define ASSERT(x, ...)          assert(x)
#define ASSERT_EQUAL(x, y, ...) assert((x) == (y))
#define UNUSED_VALUE(x)         ((void)(x))
#define TEST_CALL(...)          ((void)0)

struct Touch
{
  int m_id = -1;
  int m_location = 0;
};
using Fingers = std::array<Touch, 2>;
struct TouchEvent
{
  enum Type
  {
    TOUCH_DOWN,
    TOUCH_UP,
    TOUCH_MOVE,
    TOUCH_CANCEL
  } type;
  Fingers touches;
  auto GetTouchType() const { return type; }
  auto const & GetTouches() const { return touches; }
  auto const & GetFirstTouch() const { return touches.front(); }
  void PrepareTouches(Fingers const &) {}
};
struct Animation
{
  enum class Type
  {
    KineticScroll
  };
  void FinishAnimations(Type, bool, bool) {}
};
struct Listener
{
  int taps = 0, zooms = 0, starts = 0, ends = 0;
  void OnTouchMapAction(TouchEvent::Type, bool) {}
  void OnTwoFingersTap() { ++zooms; }
  void OnDoubleTap(int) { ++zooms; }
  void OnTap(int, bool) { ++taps; }
  void OnScaleStarted() { ++starts; }
  void OnScaleEnded() { ++ends; }
};
namespace m2
{
using PointD = int;
}

struct UserEventStream
{
#include "states.inc"
  Fingers m_touches{};
  std::array<int, 2> m_twoFingersTouches{};
  Animation m_animationSystem;
  Listener listener;
  Listener * m_listener = &listener;
  int m_startDragOrg = 0, m_startDoubleTapAndHold = 0;
  int const kDoubleTapPauseMs = 250;
  struct Timer
  {
    int ms = 0;
    void Reset() { ms = 0; }
    int ElapsedMilliseconds() const { return ms; }
  } m_touchTimer;

  size_t GetValidTouchesCount(Fingers const & f) { return f[1].m_id == -1 ? 1 : 2; }
  bool TouchMove(Fingers const &) { return false; }
  bool TryBeginFilter(Touch const &) { return false; }
  bool DetectForceTap(Touch const &) { return false; }
  void EndFilter(Touch const &) { assert(false); }
  void CancelFilter(Touch const &) { assert(false); }
  void BeginScale(Touch const &, Touch const &) { assert(false); }
  void EndScale(Touch const &, Touch const &) { assert(false); }
  bool EndDrag(Touch const &, bool)
  {
    assert(false);
    return false;
  }
#include "gestures.inc"
};

int main()
{
  using E = TouchEvent;
  Fingers const one = {Touch{0}, Touch{}};
  Fingers const two = {Touch{0}, Touch{1}};
  int failures = 0;
  enum Gesture
  {
    CancelTwo,
    CancelDouble,
    CancelHold,
    CancelSingle,
    CancelWaiting,
    FinishTwo,
    FinishDouble,
    InternalCamera
  };
  for (auto mode :
       {CancelTwo, CancelDouble, CancelHold, CancelSingle, CancelWaiting, FinishTwo, FinishDouble, InternalCamera})
  {
    UserEventStream s{};
    s.m_state = s.STATE_EMPTY;
    s.ProcessTouch({E::TOUCH_DOWN, one});
    if (mode == CancelTwo || mode == FinishTwo)
      s.ProcessTouch({E::TOUCH_DOWN, two});
    else if (mode == CancelWaiting)
    {
      s.ProcessTouch({E::TOUCH_UP, one});
      assert(s.m_state == s.STATE_WAIT_DOUBLE_TAP);
    }
    else if (mode != CancelSingle)
    {
      s.ProcessTouch({E::TOUCH_UP, one});
      s.ProcessTouch({E::TOUCH_DOWN, one});
      if (mode == CancelHold)
        s.StartDoubleTapAndHold(one.front());
    }
    if (mode == FinishTwo)
      s.ProcessTouch({E::TOUCH_UP, two});
    else if (mode == FinishDouble || mode == InternalCamera)
    {
      if (mode == InternalCamera)
        s.TouchCancel(one);
      s.ProcessTouch({E::TOUCH_UP, one});
    }
    else
      s.ProcessTouch({E::TOUCH_CANCEL, mode == CancelTwo ? two : one});
    for (int i = 0; i != 3; ++i)
    {
      s.ProcessTouch({E::TOUCH_DOWN, one});
      s.ProcessTouch({E::TOUCH_UP, one});
      s.m_touchTimer.ms = 500;
      if (s.m_state == s.STATE_WAIT_DOUBLE_TAP)
        s.DetectShortTap(one.front());
    }
    auto const & l = s.listener;
    if (l.taps != 3 || l.zooms != (mode == FinishTwo || mode == FinishDouble || mode == InternalCamera) ||
        l.ends != l.starts || s.m_state != s.STATE_EMPTY)
    {
      std::cerr << "case " << mode << " taps " << l.taps << " zooms " << l.zooms << " scale " << l.starts << "/"
                << l.ends << "\n";
      ++failures;
    }
  }
  return failures;
}

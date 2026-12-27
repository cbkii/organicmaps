#include "testing/testing.hpp"

#include "drape_frontend/message_queue.hpp"
#include "drape_frontend/threads_commutator.hpp"

#include <array>
#include <chrono>
#include <future>
#include <thread>

namespace message_queue_tests
{
using namespace std::chrono_literals;

class TestMessage : public df::Message
{
public:
  TestMessage(int id, Type type, int * destroyed = nullptr) : m_id(id), m_type(type), m_destroyed(destroyed) {}
  ~TestMessage() override
  {
    if (m_destroyed)
      ++*m_destroyed;
  }
  Type GetType() const override { return m_type; }

  int const m_id;

private:
  Type const m_type;
  int * m_destroyed;
};

int PopId(df::MessageQueue & queue)
{
  auto const msg = queue.PopMessage(false /* waitForMessage */);
  TEST(msg != nullptr, ());
  return static_cast<TestMessage *>(msg.get())->m_id;
}

drape_ptr<df::Message> WaitForResult(df::MessageQueue & queue, std::future<drape_ptr<df::Message>> & result)
{
  auto const status = result.wait_for(5s);
  if (status != std::future_status::ready)
    queue.CancelWait();
  TEST(status == std::future_status::ready, ());
  return result.get();
}

void AwaitWaiting(df::MessageQueue & queue)
{
  auto const deadline = std::chrono::steady_clock::now() + 2s;
  while (!queue.IsWaiting() && std::chrono::steady_clock::now() < deadline)
    std::this_thread::sleep_for(1ms);
  bool const waiting = queue.IsWaiting();
  if (!waiting)
    queue.CancelWait();
  TEST(waiting, ("consumer did not enter its blocking wait"));
}

UNIT_TEST(RenderContext_OnlyOneCompletionPerPair)
{
  using Pair = df::ThreadsCommutator;
  Pair first, second;
  TEST(!first.MarkContextReady(Pair::RenderThread), ());
  TEST(!first.MarkContextReady(Pair::RenderThread), ());
  TEST(!second.MarkContextReady(Pair::ResourceUploadThread), ());
  TEST(first.MarkContextReady(Pair::ResourceUploadThread), ());
  TEST(second.MarkContextReady(Pair::RenderThread), ());
  TEST(!first.MarkContextReady(Pair::RenderThread), ());
  first.MarkContextLost(Pair::RenderThread);
  TEST(first.MarkContextReady(Pair::RenderThread), ());
  first.MarkContextLost(Pair::RenderThread);
  first.MarkContextLost(Pair::ResourceUploadThread);
  auto upload = std::async(std::launch::async, [&first] { return first.MarkContextReady(Pair::ResourceUploadThread); });
  bool const draw = first.MarkContextReady(Pair::RenderThread);
  TEST(draw != upload.get(), ());
}

UNIT_TEST(MessageQueue_PausedPresentationRetainsWorkUntilResume)
{
  df::MessageQueue queue;
  queue.PushMessage(make_unique_dp<TestMessage>(1, df::Message::Type::Invalidate), df::MessagePriority::Normal);
  auto result = std::async(std::launch::async, [&queue] { queue.WaitForResume(); });
  AwaitWaiting(queue);
  queue.PushMessage(make_unique_dp<TestMessage>(2, df::Message::Type::Invalidate), df::MessagePriority::Normal);
  TEST(result.wait_for(20ms) == std::future_status::timeout, ());
  queue.CancelWait();
  TEST(result.wait_for(500ms) == std::future_status::ready, ());
  result.get();
  TEST_EQUAL(PopId(queue), 1, ());
  TEST_EQUAL(PopId(queue), 2, ());

  // Resume or shutdown can win the race with entering the presentation wait.
  queue.CancelWait();
  auto resumed = std::async(std::launch::async, [&queue] { queue.WaitForResume(); });
  TEST(resumed.wait_for(500ms) == std::future_status::ready, ());
  resumed.get();
  auto next = std::async(std::launch::async, [&queue] { return queue.PopMessage(true); });
  AwaitWaiting(queue);
  queue.CancelWait();
  TEST(WaitForResult(queue, next) == nullptr, ());
}

UNIT_TEST(MessageQueue_CancelBeforeWait)
{
  df::MessageQueue queue;
  queue.CancelWait();

  auto result = std::async(std::launch::async, [&queue] { return queue.PopMessage(true); });
  TEST(WaitForResult(queue, result) == nullptr, ());
}

UNIT_TEST(MessageQueue_CancelSurvivesNonBlockingPop)
{
  df::MessageQueue queue;
  queue.CancelWait();
  TEST(queue.PopMessage(false) == nullptr, ());

  auto result = std::async(std::launch::async, [&queue] { return queue.PopMessage(true); });
  TEST(WaitForResult(queue, result) == nullptr, ());
}

// A queued message wins over a pending cancellation and consumes it: the wait did end, so callers must
// not expect the cancellation to resurface as a later nullptr.
UNIT_TEST(MessageQueue_MessageWinsOverPendingCancel)
{
  df::MessageQueue queue;
  queue.PushMessage(make_unique_dp<TestMessage>(1, df::Message::Type::Invalidate), df::MessagePriority::Normal);
  queue.CancelWait();

  auto const msg = queue.PopMessage(true);
  TEST(msg != nullptr, ());
  TEST_EQUAL(static_cast<TestMessage *>(msg.get())->m_id, 1, ());

  auto result = std::async(std::launch::async, [&queue] { return queue.PopMessage(true); });
  TEST(result.wait_for(200ms) == std::future_status::timeout, ());
  queue.CancelWait();
  TEST(WaitForResult(queue, result) == nullptr, ());
}

UNIT_TEST(MessageQueue_CancelRacingWithWait)
{
  df::MessageQueue queue;
  std::promise<void> started;
  auto result = std::async(std::launch::async, [&queue, &started]
  {
    started.set_value();
    return queue.PopMessage(true);
  });
  started.get_future().wait();
  AwaitWaiting(queue);
  queue.CancelWait();

  TEST(WaitForResult(queue, result) == nullptr, ());
}

UNIT_TEST(MessageQueue_PushRacingWithWait)
{
  df::MessageQueue queue;
  std::promise<void> started;
  auto result = std::async(std::launch::async, [&queue, &started]
  {
    started.set_value();
    return queue.PopMessage(true);
  });
  started.get_future().wait();
  AwaitWaiting(queue);
  queue.PushMessage(make_unique_dp<df::Message>(), df::MessagePriority::Normal);

  TEST(WaitForResult(queue, result) != nullptr, ());
}

// UberHighSingleton jumps the whole queue and is deduplicated by message type, High overtakes Normal but
// stays behind UberHighSingleton, and Low is drained only after everything else.
UNIT_TEST(MessageQueue_PriorityOrder)
{
  using Type = df::Message::Type;
  df::MessageQueue queue;
  queue.PushMessage(make_unique_dp<TestMessage>(1, Type::Invalidate), df::MessagePriority::Normal);
  queue.PushMessage(make_unique_dp<TestMessage>(2, Type::Invalidate), df::MessagePriority::Low);
  queue.PushMessage(make_unique_dp<TestMessage>(3, Type::Invalidate), df::MessagePriority::High);
  queue.PushMessage(make_unique_dp<TestMessage>(4, Type::UpdateReadManager), df::MessagePriority::UberHighSingleton);
  queue.PushMessage(make_unique_dp<TestMessage>(5, Type::FlushTile), df::MessagePriority::UberHighSingleton);
  queue.PushMessage(make_unique_dp<TestMessage>(6, Type::UpdateReadManager), df::MessagePriority::UberHighSingleton);

  TEST_EQUAL(PopId(queue), 5, ());
  TEST_EQUAL(PopId(queue), 4, ());
  TEST_EQUAL(PopId(queue), 3, ());
  TEST_EQUAL(PopId(queue), 1, ());
  TEST_EQUAL(PopId(queue), 2, ());
  TEST(queue.PopMessage(false) == nullptr, ());
}

// Filtering drops matching messages both from the queue and on arrival, until it is disabled;
// InstantFilter makes a single pass and leaves no filter installed.
UNIT_TEST(MessageQueue_Filtering)
{
  using Type = df::Message::Type;
  auto isInvalidate = [](ref_ptr<df::Message> m) { return m->GetType() == Type::Invalidate; };

  df::MessageQueue queue;
  queue.PushMessage(make_unique_dp<TestMessage>(1, Type::Invalidate), df::MessagePriority::Normal);
  queue.PushMessage(make_unique_dp<TestMessage>(2, Type::FlushTile), df::MessagePriority::Normal);

  queue.EnableMessageFiltering(isInvalidate);
  queue.PushMessage(make_unique_dp<TestMessage>(3, Type::Invalidate), df::MessagePriority::Normal);
  TEST_EQUAL(PopId(queue), 2, ());
  TEST(queue.PopMessage(false) == nullptr, ());

  queue.DisableMessageFiltering();
  queue.PushMessage(make_unique_dp<TestMessage>(4, Type::Invalidate), df::MessagePriority::Normal);
  queue.InstantFilter(isInvalidate);
  queue.PushMessage(make_unique_dp<TestMessage>(5, Type::Invalidate), df::MessagePriority::Normal);
  TEST_EQUAL(PopId(queue), 5, ());
}

UNIT_TEST(MessageQueue_FilterMixedPriorities)
{
  using Type = df::Message::Type;
  std::array<int, 13> destructionCounts = {};
  std::array<int, 13> filterCounts = {};
  df::MessageQueue queue;
  auto push = [&](int id, df::MessagePriority priority, Type type = Type::Invalidate)
  { queue.PushMessage(make_unique_dp<TestMessage>(id, type, &destructionCounts[id]), priority); };
  for (int id = 1; id <= 4; ++id)
    push(id, df::MessagePriority::Normal);
  for (int id = 5; id <= 6; ++id)
    push(id, df::MessagePriority::High);
  push(7, df::MessagePriority::UberHighSingleton);
  push(8, df::MessagePriority::UberHighSingleton, Type::UpdateReadManager);
  for (int id = 9; id <= 12; ++id)
    push(id, df::MessagePriority::Low);

  queue.InstantFilter([&](ref_ptr<df::Message> message)
  {
    auto const id = static_cast<TestMessage *>(message.get())->m_id;
    ++filterCounts[id];
    return id % 2 != 0;
  });

  for (int id = 1; id <= 12; ++id)
  {
    TEST_EQUAL(filterCounts[id], 1, (id));
    TEST_EQUAL(destructionCounts[id], id % 2, (id));
  }
  for (int const id : {8, 6, 2, 4, 10, 12})
    TEST_EQUAL(PopId(queue), id, ());
  TEST(queue.PopMessage(false) == nullptr, ());
  for (int id = 1; id <= 12; ++id)
    TEST_EQUAL(destructionCounts[id], 1, (id));
}
}  // namespace message_queue_tests

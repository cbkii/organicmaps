#pragma once

#include "drape_frontend/message.hpp"

#include "drape/drape_diagnostics.hpp"
#include "drape/pointers.hpp"

#include <condition_variable>
#include <deque>
#include <functional>
#include <mutex>

namespace df
{
// The queue has a single consumer: only one thread may call PopMessage(), since one cancellation
// flag and notify_one() cannot serve several waiters.
class MessageQueue
{
public:
  // Returns the highest priority message, or nullptr if the queue is empty and waitForMessage is
  // false, or if the wait was interrupted by CancelWait(). A queued message wins over a pending
  // cancellation and consumes it, so a cancelled wait is not guaranteed to be observed as a nullptr.
  drape_ptr<Message> PopMessage(bool waitForMessage);
  void PushMessage(drape_ptr<Message> && message, MessagePriority priority);
  // Wait for a lifecycle wakeup or the one-second timeout while the surface is unavailable.
  void WaitForResume();
  // Interrupts the current or next blocking wait. A PopMessage(false) leaves it pending.
  void CancelWait();
  // Diagnostic observation under the queue mutex; true only while the consumer is waiting.
  bool IsWaiting() const;
  void Clear();

  using FilterMessageFn = std::function<bool(ref_ptr<Message>)>;
  void EnableMessageFiltering(FilterMessageFn && filter);
  void DisableMessageFiltering();
  void InstantFilter(FilterMessageFn && filter);

#ifdef DEBUG_MESSAGE_QUEUE
  bool IsEmpty() const;
  size_t GetSize() const;
#endif

private:
  void FilterMessagesImpl();

  mutable std::mutex m_mutex;
  std::condition_variable m_condition;
  // Sticky until WaitForResume() or PopMessage(true), even if a message is already queued.
  bool m_cancelPending = false;
  bool m_isWaiting = false;
  using TMessageNode = std::pair<drape_ptr<Message>, MessagePriority>;
  std::deque<TMessageNode> m_messages;
  std::deque<drape_ptr<Message>> m_lowPriorityMessages;
  FilterMessageFn m_filter;
};
}  // namespace df

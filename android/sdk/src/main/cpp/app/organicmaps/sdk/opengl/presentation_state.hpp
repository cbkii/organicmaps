#pragma once

#include <atomic>
#include <cstdint>
#include <functional>
#include <mutex>

namespace android
{
// One factory-owned observation shared with its render context. No EGL/UI calls.
class PresentationState
{
public:
  using Handler = std::function<void(bool, uint64_t)>;

  // The UI can pause the factory before its render thread creates a context.
  bool SetAvailable(bool available) { return m_available.exchange(available) != available; }
  bool IsAvailable() const { return m_available.load(); }

  void SetHandler(Handler handler)
  {
    Handler notify;
    bool ready;
    uint64_t generation;
    {
      std::lock_guard<std::mutex> lock(m_mutex);
      m_handler = std::move(handler);
      notify = m_handler;
      ready = m_ready;
      generation = m_generation;
    }
    if (notify)
      notify(ready, generation);
  }
  void Reset()
  {
    Handler notify;
    uint64_t generation;
    {
      std::lock_guard<std::mutex> lock(m_mutex);
      m_ready = false;
      ++m_surfaceGeneration;
      generation = ++m_generation;
      notify = m_handler;
    }
    if (notify)
      notify(false, generation);
  }
  uint64_t BeginFrame() const { return m_surfaceGeneration.load(); }
  void Presented(bool ready, uint64_t surfaceGeneration)
  {
    Handler notify;
    uint64_t generation;
    {
      std::lock_guard<std::mutex> lock(m_mutex);
      if (surfaceGeneration != m_surfaceGeneration || m_ready == ready)
        return;
      m_ready = ready;
      // Every state edge has an ordering token: snapshot callbacks may race the render thread.
      generation = ++m_generation;
      notify = m_handler;
    }
    if (notify)
      notify(ready, generation);
  }

private:
  std::mutex m_mutex;
  Handler m_handler;
  bool m_ready = false;
  uint64_t m_generation = 1;
  std::atomic<uint64_t> m_surfaceGeneration{1};
  std::atomic<bool> m_available{true};
};
}  // namespace android

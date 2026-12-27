#pragma once

#include "drape/pointers.hpp"

#include <atomic>
#include <cstdint>
#include <map>

namespace df
{

class Message;
enum class MessagePriority;
class BaseRenderer;

class ThreadsCommutator
{
public:
  enum ThreadName
  {
    RenderThread,
    ResourceUploadThread
  };

  void RegisterThread(ThreadName name, BaseRenderer * acceptor);
  void PostMessage(ThreadName name, drape_ptr<Message> && message, MessagePriority priority);

  // The two registered renderers belong to this engine. Only the thread
  // that completes the pair may announce initialization, even across recovery.
  bool MarkContextReady(ThreadName name)
  {
    uint8_t const own = name == RenderThread ? 1 : 2;
    return m_readyContexts.fetch_or(own) == (own == 1 ? 2 : 1);
  }

  void MarkContextLost(ThreadName name) { m_readyContexts.fetch_and(name == RenderThread ? 2 : 1); }

private:
  std::atomic<uint8_t> m_readyContexts{0};
  using TAcceptorsMap = std::map<ThreadName, BaseRenderer *>;
  TAcceptorsMap m_acceptors;
};

}  // namespace df

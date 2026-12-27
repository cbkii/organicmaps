// Run the real request and chunk strategy with a FIFO, in-memory files and a controlled transport.
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <cstring>
#include <deque>
#include <functional>
#include <map>
#include <memory>
#include <optional>
#include <sstream>
#include <string>
#include <thread>
#include <vector>

namespace threads
{
using ThreadID = std::thread::id;
ThreadID GetCurrentThreadID()
{
  return std::this_thread::get_id();
}
}  // namespace threads

#define DOWNLOADING_FILE_EXTENSION      ".downloading"
#define RESUME_FILE_EXTENSION           ".resume"
#define LOG(...)                        ((void)0)
#define ASSERT_LESS_OR_EQUAL(a, b, ...) assert(a <= b)
#define UNUSED_VALUE(value)             ((void)(value))

std::map<std::string, std::string> files;
struct Platform
{
  static void DisableBackupForFile(auto const &) {}
  static bool IsFileExistsByFullPath(std::string const & path) { return files.contains(path); }
  static bool RemoveFileIfExists(std::string const & path) { return files.erase(path); }
};
namespace base
{
bool GetFileSize(std::string const & path, uint64_t & size)
{
  if (!files.contains(path))
    return false;
  size = files.at(path).size();
  return true;
}
void RenameFileX(std::string const & from, std::string const & to)
{
  files[to] = files.at(from);
  files.erase(from);
}
}  // namespace base

struct FileWriter
{
  struct Exception
  {};
  enum Op
  {
    OP_WRITE_TRUNCATE,
    OP_WRITE_EXISTING
  };
  std::string & data;
  explicit FileWriter(std::string const & path, Op op = OP_WRITE_TRUNCATE) : data(files[path])
  {
    if (op == OP_WRITE_TRUNCATE)
      data.clear();
  }
  void Write(void const * p, size_t count) { data.append(static_cast<char const *>(p), count); }
};
struct FileReader
{
  struct Exception
  {};
  std::string const & data;
  explicit FileReader(std::string const & path) : data(files.at(path)) {}
};
template <typename Reader>
struct ReaderSource
{
  Reader const & reader;
  size_t pos = 0;
  size_t Size() const { return reader.data.size() - pos; }
  void Read(void * out, size_t count)
  {
    assert(count <= Size());
    std::memcpy(out, reader.data.data() + pos, count);
    pos += count;
  }
};
// Only the round trip is in scope, not the on-disk varint encoding.
void WriteVarInt(FileWriter & writer, int64_t size)
{
  writer.Write(&size, sizeof(size));
}
template <typename T>
T ReadVarInt(ReaderSource<FileReader> & source)
{
  T value;
  source.Read(&value, sizeof(value));
  return value;
}

namespace platform
{
std::deque<std::function<void()>> pending;
struct GuiThread
{
  struct Result
  {
    bool m_isSuccess;
  };
  Result Push(std::function<void()> task)
  {
    pending.push_back(std::move(task));
    return {true};
  }
};
void Drain()
{
  while (!pending.empty())
  {
    auto task = std::move(pending.front());
    pending.pop_front();
    task();
  }
}

struct HttpClient
{
  struct RequestHandle
  {
    void Cancel() {}
  };
  struct Result
  {
    bool m_success;
    long m_errorCode;
  };
  struct Segment
  {
    std::string path;
    int64_t start, length, total;
  };
  static inline int requests = 0;
  explicit HttpClient(std::string const &) {}
  int64_t first = -1, last = -1;
  Segment segment{};
  void SetRange(int64_t start, int64_t end)
  {
    first = start;
    last = end;
  }
  void SetReceivedFileSegment(Segment const & target) { segment = target; }
  void LoadHeaders(bool) {}
  RequestHandle RunHttpRequestAsync(auto done)
  {
    ++requests;
    assert(segment.path == "map.downloading" && segment.total == 8 && segment.length == 4);
    assert(first == segment.start && last == first + 3 && (first == 0 || first == 4));
    pending.push_back([done, target = segment]
    {
      auto & bytes = files[target.path];
      bytes.resize(target.total);
      bytes.replace(target.start, target.length, "abcdefgh" + target.start, target.length);
      done(Result{true, 206});
    });
    return {};
  }
};
}  // namespace platform

#include "platform/chunks_download_strategy.cpp"
#include "platform/http_request.cpp"

using namespace downloader;
using namespace platform;
using Request = std::unique_ptr<HttpRequest>;

void Prepare(int saved)
{
  assert(pending.empty());
  HttpClient::requests = 0;
  files.clear();
  if (!saved)
    return;
  ChunksDownloadStrategy chunks({});
  chunks.AddChunk({0, 3}, ChunksDownloadStrategy::CHUNK_COMPLETE);
  chunks.AddChunk({4, 7}, saved == 8 ? ChunksDownloadStrategy::CHUNK_COMPLETE : ChunksDownloadStrategy::CHUNK_FREE);
  chunks.SaveChunks(8, "map.resume");
  files["map.downloading"] = std::string(saved, 'x');
}

void Deferred(int saved, bool stale, bool cancel, bool clean)
{
  Prepare(saved);
  if (stale)
    files.erase("map.downloading");
  bool const complete = saved == 8;
  int callbacks = 0;
  std::vector<std::string> servers;
  if (complete)
    servers.push_back("mirror");
  Request request;
  request.reset(HttpRequest::GetFile(servers, "map", 8, [&](HttpRequest & result)
  {
    assert(request.get() == &result);
    assert(result.GetStatus() == (complete ? DownloadStatus::Completed : DownloadStatus::Failed));
    ++callbacks;
    request.reset();
  }, {}, clean, 4));
  assert(request && request->GetStatus() == DownloadStatus::InProgress);
  assert(request->GetProgress().m_bytesDownloaded == (stale ? 0 : saved));
  assert(callbacks == 0 && HttpClient::requests == 0);
  if (cancel)
    request.reset();
  Drain();
  assert(callbacks == (cancel ? 0 : 1));
  if (complete && !cancel)
  {
    assert(files.size() == 1 && files.at("map") == "xxxxxxxx");
    return;
  }
  assert(!files.contains("map"));
  if (cancel && clean)
    assert(files.empty());
  else
  {
    assert(files.contains("map.downloading") && files.contains("map.resume"));
    assert(ChunksDownloadStrategy({}).LoadOrInitChunks("map.resume", 8, 4) == (stale ? 0 : saved));
  }
}

void Transfer(bool cancelFromProgress)
{
  Prepare(0);
  int progress = 0, completed = 0;
  Request request;
  request.reset(HttpRequest::GetFile({"mirror"}, "map", 8,
                                     [&](HttpRequest & result)
  {
    assert(result.GetStatus() == DownloadStatus::Completed);
    ++completed;
    request.reset();
  }, [&](HttpRequest & result)
  {
    ++progress;
    assert(result.GetProgress().m_bytesDownloaded == progress * 4);
    if (cancelFromProgress)
      request.reset();
  }, false, 4));
  Drain();
  assert(HttpClient::requests == (cancelFromProgress ? 1 : 2));
  assert(progress == HttpClient::requests && completed == (cancelFromProgress ? 0 : 1));
  if (!cancelFromProgress)
    assert(files.at("map") == "abcdefgh");
}

int main()
{
  Transfer(false);
  Transfer(true);
  Deferred(0, false, false, false);
  Deferred(4, true, false, false);
  Deferred(8, false, false, false);
  for (bool const clean : {false, true})
  {
    Deferred(4, false, true, clean);
    Deferred(8, false, true, clean);
  }
}

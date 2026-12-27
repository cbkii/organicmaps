// Exercise the complete JNI owner with delayed GUI callbacks and no device or network.
#include <cassert>
#include <cstdint>
#include <functional>
#include <memory>
#include <string>
#include <vector>

#define JNIEXPORT
#define JNICALL
#define LOG(...)
#define ASSERT_NOT_EQUAL(a, b, ...) assert(a != b)
using jint = int;
using jclass = void *;
using jobject = int;
using jmethodID = std::string;
std::vector<std::pair<int, int>> finished, progress;
struct JNIEnv
{
  void CallVoidMethod(int listener, std::string const & method, int result)
  {
    (method == "onFinish" ? finished : progress).emplace_back(listener, result);
  }
};
namespace jni
{
JNIEnv * GetEnv()
{
  static JNIEnv env;
  return &env;
}
jmethodID GetMethodID(JNIEnv *, jobject, char const * method, char const *)
{
  return method;
}
auto make_global_ref(int obj)
{
  return std::make_shared<jobject>(obj);
}
}  // namespace jni

enum class MapFileType
{
  Map
};
namespace platform
{
struct CountryFile
{
  int GetRemoteSize() const { return 10; }
  std::string GetName() const { return "World"; }
  std::string GetFileName(MapFileType) const { return "World.mwm"; }
};
}  // namespace platform
struct Platform
{
  enum Status
  {
    OK,
    STORAGE_DISCONNECTED,
    NOT_ENOUGH_SPACE
  };
  Status status = OK;
  Status GetWritableStorageStatus(uint64_t) const { return status; }
};
Platform & GetPlatform()
{
  static Platform p;
  return p;
}

int missing = 1;
std::vector<std::string> urls{"test"};
std::vector<std::function<void()>> waiters;
namespace storage
{
struct Storage
{
  enum class WorldStatus
  {
    READY,
    ERROR_CREATE_FOLDER,
    ERROR_MOVE_FILE,
    WAS_MOVED
  };
  WorldStatus GetForceDownloadWorlds(std::vector<platform::CountryFile> & files) const
  {
    files.resize(missing);
    return WorldStatus::READY;
  }
  int GetCurrentDataVersion() const { return 1; }
  std::string GetFilePath(std::string const &, MapFileType) const { return "World.mwm"; }
};
struct Downloader
{
  void SetDataVersion(int) {}
  void EnsureMetaConfigReady(std::function<void()> fn) { waiters.push_back(std::move(fn)); }
  std::vector<std::string> MakeUrlListLegacy(std::string const &) const { return urls; }
};
auto GetDownloader()
{
  return std::make_unique<Downloader>();
}
}  // namespace storage

struct Framework
{
  storage::Storage const & GetStorage() const
  {
    static storage::Storage s;
    return s;
  }
  void ReloadWorldMaps() {}
} framework;
Framework * g_framework = &framework;
int requests = 0;
bool refuse = false;
namespace downloader
{
enum class DownloadStatus
{
  Completed,
  InProgress
};
struct HttpRequest
{
  using Callback = std::function<void(HttpRequest &)>;
  Callback finish, update;
  struct Progress
  {
    int m_bytesDownloaded = 3;
  };
  Progress GetProgress() const { return {}; }
  DownloadStatus GetStatus() const { return DownloadStatus::Completed; }
  static HttpRequest * GetFile(std::vector<std::string> const &, std::string const &, int64_t, Callback done,
                               Callback tick, bool)
  {
    ++requests;
    if (refuse)
      return nullptr;
    return new HttpRequest{std::move(done), std::move(tick)};
  }
};
}  // namespace downloader

#include "DownloadResourcesLegacyActivity.cpp"

int main()
{
  auto discover = Java_app_organicmaps_sdk_DownloadResourcesLegacyActivity_nativeGetBytesToDownload;
  auto start = Java_app_organicmaps_sdk_DownloadResourcesLegacyActivity_nativeStartNextFileDownload;
  auto cancel = Java_app_organicmaps_sdk_DownloadResourcesLegacyActivity_nativeCancelCurrentFile;
  auto drain = []
  {
    auto batch = std::move(waiters);
    waiters.clear();
    for (auto & fn : batch)
      fn();
  };

  GetPlatform().status = Platform::STORAGE_DISCONNECTED;
  assert(discover(nullptr, nullptr) == ERR_STORAGE_DISCONNECTED);
  GetPlatform().status = Platform::NOT_ENOUGH_SPACE;
  assert(discover(nullptr, nullptr) == ERR_NOT_ENOUGH_FREE_SPACE);
  assert(!g_currentRequest && requests == 0 && waiters.empty());
  GetPlatform().status = Platform::OK;
  assert(discover(nullptr, nullptr) == 10);
  start(nullptr, nullptr, 1);
  missing = 0;  // The new Activity finds that the resources are already available.
  assert(discover(nullptr, nullptr) == 0);
  drain();
  assert(requests == 0 && finished.empty());

  missing = 1;
  assert(discover(nullptr, nullptr) == 10);
  start(nullptr, nullptr, 2);
  cancel(nullptr, nullptr);
  drain();
  assert(requests == 0);
  start(nullptr, nullptr, 3);
  assert(discover(nullptr, nullptr) == 10);
  start(nullptr, nullptr, 4);
  drain();
  assert(requests == 1 && g_currentRequest);
  auto stale = g_currentRequest;
  cancel(nullptr, nullptr);
  start(nullptr, nullptr, 5);
  drain();
  auto active = g_currentRequest;
  stale->update(*stale);
  stale->finish(*stale);
  assert(progress.empty() && finished.empty() && active && active == g_currentRequest);
  active->update(*active);
  active->finish(*active);
  assert(progress.size() == 1 && progress[0] == std::make_pair(5, 3));
  assert(finished.size() == 1 && finished[0] == std::make_pair(5, ERR_DOWNLOAD_SUCCESS));
  assert(start(nullptr, nullptr, 5) == ERR_NO_MORE_FILES);

  assert(discover(nullptr, nullptr) == 10);
  refuse = true;
  start(nullptr, nullptr, 6);
  drain();
  assert(finished.size() == 2 && finished[1] == std::make_pair(6, ERR_DISK_ERROR));
  assert(!g_currentRequest);
  refuse = false;
  urls.clear();
  start(nullptr, nullptr, 7);
  drain();
  assert(finished.size() == 3 && finished[2] == std::make_pair(7, ERR_DOWNLOAD_ERROR));
  assert(!g_currentRequest && requests == 3);
  urls = {"test"};
  start(nullptr, nullptr, 8);
  drain();
  assert(g_currentRequest && requests == 4);
}

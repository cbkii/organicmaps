// Real ReadMetalineTask, with deterministic file and data-source boundaries.
#include <cassert>
#include <cmath>
#include <cstdint>
#include <vector>
#define ASSERT(test, ...) assert(test)
constexpr int METALINES_FILE_TAG = 1;
constexpr double kMwmPointAccuracy = 1e-6;
enum class MapFileType { Map };
struct MwmSet
{
  struct MwmId
  {
    bool IsAlive() const { return true; }
    bool IsRegistered() const { return true; }
    MwmId const * GetInfo() const { return this; }
    MwmId const & GetLocalFile() const { return *this; }
    int GetPath(MapFileType) const { return 1; }
  };
};
struct FeatureID
{
  MwmSet::MwmId m_id;
  uint32_t m_index;
  bool operator<(FeatureID const & other) const { return m_index < other.m_index; }
};
namespace m2
{
struct PointD
{
  int x;
  bool EqualDxDy(PointD const & other, double) const { return x == other.x; }
};
using SharedSpline = std::vector<PointD>;
}
struct FeatureType
{
  FeatureID m_id;
  static int constexpr BEST_GEOMETRY = 1;
  void ParseGeometry(int) {}
  size_t GetPointsCount() const { return 2; }
  m2::PointD GetPoint(size_t i) const { return {static_cast<int>(i)}; }
  FeatureID GetID() const { return m_id; }
};

struct Reader { struct Exception {}; };
struct FilesContainerR { explicit FilesContainerR(int) {} int GetReader(int) const { return 0; } };
struct ReaderSource
{
  explicit ReaderSource(int) {}
  // Section version, three metalines, then each length and its feature IDs.
  std::vector<int> input = {1, 3, 1, 1, 2, 2, -3, 1, 4};
  size_t next = 0;
  int Get() { return input.at(next++); }
};
template <class T> T ReadPrimitiveFromSource(ReaderSource & src) { return src.Get(); }
template <class T> T ReadVarUint(ReaderSource & src) { return src.Get(); }
template <class T> T ReadVarInt(ReaderSource & src) { return src.Get(); }

namespace df
{
class MapDataProvider
{
public:
  int missingOnRead, reads = 0;
  void ReadFeatures(auto const & fn, std::vector<FeatureID> const & ids)
  {
    if (++reads == missingOnRead)
      return;  // DataSource skips all IDs of an unregistered map.
    for (auto const & id : ids)
    {
      FeatureType feature{id};
      fn(feature);
    }
  }
};
}
#include "drape_frontend/read_metaline_task.cpp"

int main()
{
  for (int missing : {0, 1, 2, 3})
  {
    df::MapDataProvider model{missing};
    df::ReadMetalineTask task(model, {});
    task.Run();
    assert(model.reads == (missing ? missing : 3));
    df::MetalineCache cache;
    assert(task.UpdateCache(cache) == !missing);
    assert(cache.size() == (missing ? 0 : 4));
    assert(!task.UpdateCache(cache));
  }
}

"""Compile production owners and selected routing methods against controlled boundaries.

The queue and course tests use their real headers and retained tests. AsyncRouter uses
controlled domain/platform boundaries to execute its real worker, mutexes, request and
callback lifecycle. This is not a full map-engine, driver or bookmark integration test.
"""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]
SUPPORT = ROOT / 'android/tools/native_owner_tests'


class NativeOwnersTest(unittest.TestCase):
    def build(self, root, sources, extra=()):
        compiler = shutil.which('c++') or shutil.which('g++')
        if not compiler:
            self.skipTest('NOT_RUN: C++23 compiler unavailable')
        output = root / 'tests'
        result = subprocess.run([compiler, '-std=c++23', '-DRELEASE', '-pthread',
                                 '-I', str(root), '-I', str(SUPPORT), '-I', str(ROOT / 'libs'),
                                 *extra, *map(str, sources), '-o', str(output)],
                                capture_output=True, text=True, timeout=90)
        self.assertEqual(result.returncode, 0, result.stderr)
        subprocess.run([str(output)], check=True, timeout=30)

    def boundaries(self, root):
        for path, content in {
            'testing/testing.hpp': '#include "test_support.hpp"',
            'base/assert.hpp': '''#pragma once
#include <cassert>
#include <cstdint>
#define CHECK_EQUAL(x,y,...) assert((x)==(y))
#define ASSERT_GREATER(x,y,...) assert((x)>(y))
#define ASSERT(x,...) assert(x)
#define ASSERT_EQUAL(x,y,...) assert((x)==(y))
#define CHECK(x,...) assert(x)
#define VERIFY(x,...) assert(x)
#define UNREACHABLE() std::terminate()
''',
        }.items():
            file = root / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(content)

    def test_provider_and_display_across_a_stopped_turn(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.boundaries(root)
            # The host workflow has no Boost submodule. math.cpp needs only
            # the exact-width integral types for the ULP comparison.
            (root / 'boost').mkdir()
            (root / 'boost/integer.hpp').write_text('''#include <climits>
#include <cstdint>
namespace boost {
template<int> struct int_t;
template<int> struct uint_t;
template<> struct int_t<32> {using exact=int32_t;};
template<> struct int_t<64> {using exact=int64_t;};
template<> struct uint_t<32> {using exact=uint32_t;};
template<> struct uint_t<64> {using exact=uint64_t;};
}
''')
            with (root / 'base/assert.hpp').open('a') as out:
                out.write('#define ASSERT_LESS(x,y,...) assert((x)<(y))\n')
            for name in ('routing','platform','geometry'):
                (root / name).mkdir()
            for name in ('base/logging.hpp','platform/platform.hpp','platform/settings.hpp',
                         'routing/free_driving_area_context.hpp'):
                (root / name).touch()
            (root / 'base/timer.hpp').write_text(
                '#pragma once\nnamespace base {struct Timer {static double LocalTime(){return 100;}};}\n')
            (root / 'geometry/mercator.hpp').write_text('''#pragma once
#include "geometry/point2d.hpp"
namespace mercator {
inline double XToLon(double x){return x;}
inline double YToLat(double y){return y;}
inline m2::PointD FromLatLon(double lat,double lon){return {lon,lat};}
inline double DistanceOnEarth(m2::PointD a,m2::PointD b){return std::hypot(a.x-b.x,a.y-b.y);}
inline int RectByCenterXYAndSizeInMeters(m2::PointD,double){return 0;}
}
''')
            routing = ROOT / 'libs/routing'
            header = (routing / 'routing_session.hpp').read_text()
            start = header.index('  void SetFreeDrivingRoadSnapEnabled(')
            declarations = header[start:header.index('GetCurrentRoadSpeedLimit() const;',start)] + 'GetCurrentRoadSpeedLimit() const;'
            members = header[header.index('  PositionAccumulator m_freeDrivingPositionAccumulator;'):]
            members = members[:members.index(';',members.index('m_freeDrivingLastPersistenceTimestamp')) + 1]
            (root / 'free_driving_members.inc').write_text(declarations+'\n'+members+'\n')
            (root / 'routing/routing_session.hpp').write_text('#include "free_driving_fixture.hpp"\n')
            # Use the unmodified spatial query and graph walk, omitting the
            # unrelated map-file classifiers and conditional speed reader.
            router = (routing / 'index_router_free_driving.cpp').read_text()
            graph = router[router.index('#include "geometry/mercator.hpp"'):router.index('free_driving_snap::RoadClass ToRoadClass')]
            graph += '}\n'+router[router.index('void IndexRouter::FindClosestProjectionsToRoad('):
                                  router.index('bool IndexRouter::GetFreeDrivingRoadMetadata(')]+'}\n'
            (root / 'graph.cpp').write_text('#include "routing/routing_session.hpp"\n'+graph)
            self.build(root, [SUPPORT / 'free_driving_owner.cpp', root / 'graph.cpp',
                              routing / 'routing_session_free_driving.cpp',routing / 'free_driving_road_matcher.cpp',
                              routing / 'position_accumulator.cpp', ROOT / 'libs/base/math.cpp'])
            subprocess.run([str(root/'tests'), 'bounds'],check=True,timeout=10)

    def test_extrapolator_stops_at_horizon_and_emits_each_free_driving_fix_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.boundaries(root)
            with (root / 'base/assert.hpp').open('a') as out:
                out.write('#define CHECK_NOT_EQUAL(x,y,...) assert((x)!=(y))\n')
            (root / 'base/logging.hpp').touch()
            (root / 'platform').mkdir()
            (root / 'platform/platform.hpp').write_text('''#pragma once
#include <cassert>
#include <chrono>
#include <deque>
#include <functional>
struct Platform {
  enum class Thread { Gui, Background };
  std::deque<std::function<void()>> queue;
  unsigned delays=0;
  void RunTask(Thread, std::function<void()> fn) { queue.push_back(fn); }
  void RunDelayedTask(Thread thread, std::chrono::milliseconds delay, std::function<void()> fn) {
    assert(thread==Thread::Background && delay.count()==200);
    ++delays;
    queue.push_back(fn);
  }
  void Step() {
    assert(!queue.empty());
    auto fn=queue.front();
    queue.pop_front();
    fn();
  }
  void Drain() {
    unsigned budget=40;
    while (!queue.empty()) { assert(budget--); Step(); }
  }
};
inline Platform & GetPlatform() { static Platform platform; return platform; }
''')
            self.build(root, [SUPPORT / 'extrapolator_owner.cpp', ROOT / 'libs/map/extrapolation/extrapolator.cpp',
                              ROOT / 'libs/geometry/distance_on_sphere.cpp'], ['-O2', '-ffast-math'])

    def test_interrupted_touches_release_the_next_single_tap(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stream = ROOT / 'libs/drape_frontend/user_event_stream'
            header = stream.with_suffix('.hpp').read_text()
            source = stream.with_suffix('.cpp').read_text()
            begin = header.index('enum ERecognitionState')
            (root / 'states.inc').write_text(header[begin:header.index('} m_state;', begin) + len('} m_state;')])

            def method(name):
                offset = source.index('UserEventStream::' + name + '(')
                return source[source.rindex('\n', 0, offset):source.index('\n}', offset) + 2].replace(
                    'UserEventStream::', '')

            methods = ('ProcessTouch', 'TouchDown', 'TouchUp', 'TouchCancel', 'UpdateTouches',
                       'BeginTwoFingersTap', 'EndTwoFingersTap', 'BeginTapDetector', 'EndTapDetector',
                       'DetectDoubleTap', 'PerformDoubleTap', 'CancelTapDetector', 'DetectShortTap',
                       'StartDoubleTapAndHold', 'EndDoubleTapAndHold')
            (root / 'gestures.inc').write_text('\n'.join(map(method, methods)))
            self.build(root, [SUPPORT / 'touch_cancel.cpp'])

    def test_download_terminal_and_owner_cancellation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.boundaries(root)
            for stub in ('base/logging', 'base/thread', 'base/macros', 'defines', 'platform/gui_thread',
                         'platform/http_client', 'platform/platform', 'coding/file_writer', 'coding/file_reader',
                         'coding/varint', 'coding/internal/file_data'):
                path = root / (stub + '.hpp')
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            self.build(root, [SUPPORT / 'file_download.cpp'], ['-URELEASE', '-DDEBUG', '-D_GLIBCXX_ASSERTIONS'])

    def test_world_resource_download_replacement_and_cancel(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = ROOT / 'android/sdk/src/main/cpp/app/organicmaps/sdk/DownloadResourcesLegacyActivity.cpp'
            # Stage the unmodified owner beside controlled framework, transport and JNI boundaries.
            shutil.copyfile(source, root / source.name)
            for line in source.read_text().splitlines():
                if line.startswith('#include "'):
                    header = root / line.split('"')[1]
                    header.parent.mkdir(parents=True, exist_ok=True)
                    header.touch()
            self.build(root, [SUPPORT / 'world_download_owner.cpp'], ['-D_GLIBCXX_ASSERTIONS'])

    def test_metalines_discard_partial_cache_when_map_disappears(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ('indexer/feature_decl.hpp', 'geometry/spline.hpp', 'drape_frontend/map_data_provider.hpp',
                         'coding/files_container.hpp', 'coding/varint.hpp', 'defines.hpp'):
                header = root / name
                header.parent.mkdir(parents=True, exist_ok=True)
                header.touch()
            self.build(root, [SUPPORT / 'metaline_owner.cpp'], ['-O2', '-D_GLIBCXX_ASSERTIONS'])

    def test_complete_message_queue_owner_and_retained_course_tests(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.boundaries(root)
            self.build(root, [SUPPORT / 'runner.cpp', ROOT / 'libs/drape_frontend/message_queue.cpp',
                             ROOT / 'libs/drape_frontend/drape_frontend_tests/message_queue_tests.cpp',
                             ROOT / 'libs/drape_frontend/drape_frontend_tests/my_position_driving_policy_tests.cpp'],
                       ['-O2', '-ffast-math'])

    def test_complete_async_router_worker_owner(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.boundaries(root)
            for header in ('absent_regions_finder', 'checkpoints', 'route', 'router', 'router_delegate', 'routing_callbacks'):
                path = root / 'routing' / (header + '.hpp')
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('#include "router_contracts.hpp"')
            for name, text in {
                'platform/platform.hpp': '#include "router_contracts.hpp"',
                'base/logging.hpp': '#define LOG(...) ((void)0)',
                'base/thread.hpp': '#pragma once\n#include <thread>\nnamespace threads {using SimpleThread=std::thread;}',
            }.items():
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text)
            self.build(root, [SUPPORT / 'async_router_owner.cpp', ROOT / 'libs/routing/async_router.cpp'])

    def test_save_route_requires_both_editable_marks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            router = (ROOT / 'libs/map/routing_manager.cpp').read_text()
            begin = router.index('kml::TrackId RoutingManager::SaveRoute()')
            (root / 'save_route.inc').write_text(router[begin:router.index('\n}', begin) + 2])
            self.build(root, [SUPPORT / 'save_route.cpp'], ['-D_GLIBCXX_ASSERTIONS'])

    def test_cross_map_search_balance_and_short_circuit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.boundaries(root)
            for stub in ('routing_common/num_mwm_id', 'geometry/mercator', 'geometry/tree4d', 'coding/point_coding'):
                path = root / (stub + '.hpp')
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            router = (ROOT / 'libs/routing/index_router.cpp').read_text()
            methods = []
            for prefix in ('IndexRouter::RoutingResultT const * IndexRouter::RoutesCalculator::Calc(',
                           'bool IndexRouter::AreMwmsNear('):
                begin = router.index(prefix)
                methods.append(router[begin:router.index('\n}', begin) + 2])
            (root / 'search.inc').write_text('\n'.join(methods))
            self.build(root, [SUPPORT / 'routing_search.cpp'])

    def test_overlay_stats_do_not_wake_an_unused_renderer(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.boundaries(root)
            (root / 'indexer').mkdir()
            (root / 'indexer/feature_decl.hpp').write_text('''#pragma once
#include <cassert>
#include <cstdint>
#define ASSERT_GREATER_OR_EQUAL(x,y,...) assert((x)>=(y))
namespace m2 { struct PointD { static PointD Zero(){return {};} }; }
using FeatureID = int;
''')
            frontend = (ROOT / 'libs/drape_frontend/frontend_renderer.cpp').read_text()

            def method(name):
                first = frontend.index('void FrontendRenderer::' + name + '()')
                return frontend[first:frontend.index('\n}', first) + 2]

            owner = root / 'overlay_stats.cpp'
            owner.write_text('''
#include "drape_frontend/overlays_tracker.hpp"
namespace df {
struct ThreadsCommutator { enum Thread { RenderThread }; };
struct Notifier {
  int scheduled = 0;
  std::function<void(uint64_t)> tick;
  void Notify(ThreadsCommutator::Thread, std::chrono::seconds, bool, std::function<void(uint64_t)> cb)
  { ++scheduled; tick = std::move(cb); }
};
struct FrontendRenderer {
  OverlaysTracker * m_overlaysTracker = nullptr;
  OverlaysShowStatsCallback m_overlaysShowStatsCallback;
  Notifier * m_notifier;
  void CollectShowOverlaysEvents();
  void ScheduleOverlayCollecting();
};
#define ASSERT(x,...) assert(x)
''' + method('CollectShowOverlaysEvents') + '\n' + method('ScheduleOverlayCollecting') + '''
}
int main() {
  df::Notifier timer;
  df::FrontendRenderer engine{nullptr, {}, &timer};
  engine.ScheduleOverlayCollecting();
  assert(timer.scheduled == 0);
  engine.CollectShowOverlaysEvents();

  df::OverlaysTracker tracker;
  int events = 0;
  engine.m_overlaysTracker = &tracker;
  engine.m_overlaysShowStatsCallback = [&](auto && items) { events += items.size(); };
  engine.ScheduleOverlayCollecting();
  assert(timer.scheduled == 1);
  assert(!tracker.StartTracking(16, false, {}, 0));
  tracker.SetTrackedOverlaysFeatures({42});
  assert(!tracker.StartTracking(4, false, {}, 0));
  assert(tracker.StartTracking(16, false, {}, 0));
  tracker.Track(42);
  tracker.FinishTracking();
  timer.tick(1);
  assert(events == 1);
  tracker.SetTrackedOverlaysFeatures({});
  assert(!tracker.StartTracking(16, false, {}, 0));
}
''')
            self.build(root, [owner, ROOT / 'libs/drape_frontend/overlays_tracker.cpp'])

    def test_complete_render_read_and_queue_owners(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.boundaries(root)
            headers = {
                'drape/graphics_context.hpp': """#pragma once
namespace dp {class GraphicsContext;enum class BackgroundMode{Default};}""",
                'drape/texture_manager.hpp': '#pragma once\nnamespace dp {class TextureManager;}',
                'drape_frontend/custom_features_context.hpp': """#pragma once
#include <memory>
namespace df {struct CustomFeaturesContext {};using CustomFeaturesContextWeakPtr=std::weak_ptr<CustomFeaturesContext>;}""",
                'drape_frontend/tile_key.hpp': """#pragma once
#include "geometry/point2d.hpp"
namespace df {struct TileKey {static constexpr int kNoZoom=-1;int m_zoomLevel=15;
m2::PointI GetTileCoords()const{return {};}double GetTileXOffset()const{return 0;}
static m2::PointI NoCoordinates(){return {};}bool operator<(TileKey const&)const{return false;}
int GetWrappedDataRect()const{return 0;}};}""",
                'drape_frontend/traffic_generator.hpp': '#pragma once\n#include <vector>\nnamespace df {using TrafficSegmentsGeometry=std::vector<int>;}',
                'drape_frontend/message_subclasses.hpp': """#pragma once
#include "drape_frontend/map_shape.hpp"
#include "drape_frontend/traffic_generator.hpp"
namespace df {struct FlushTrafficGeometryMessage:Message {FlushTrafficGeometryMessage(TileKey const&,TrafficSegmentsGeometry&&){}Type GetType()const override{return Type::FlushTrafficGeometry;}};}""",
                'indexer/feature_decl.hpp': """#pragma once
struct MwmSet{using MwmId=int;};struct FeatureID{int m_mwmId=0;bool operator<(FeatureID const&o)const{return m_mwmId<o.m_mwmId;}};class FeatureType {};""",
                'drape_frontend/metaline_manager.hpp': '#pragma once\nnamespace df {struct MetalineManager {template<class T> void Update(T const&){} };}',
                'drape_frontend/map_data_provider.hpp': """#pragma once
#include "indexer/feature_decl.hpp"
#include <stdexcept>
namespace df {struct MapDataProvider {bool fail=false,m_isCountryLoadedByName=false;
template<class Fn>void ReadFeaturesID(Fn,int,int)const{if(fail)throw std::runtime_error("provider failure");}
template<class Fn,class V>void ReadFeatures(Fn,V const&)const{} };}""",
                'drape_frontend/rule_drawer.hpp': '#pragma once\nnamespace df {struct RuleDrawer {template<class T>RuleDrawer(bool,T,int){}void operator()(FeatureType&){} };}',
                'drape_frontend/tile_utils.hpp': '#pragma once\nnamespace df {inline int ClipTileZoomByMaxDataZoom(int z){return z;}}',
            }
            for name, text in headers.items():
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text)
            self.build(root, [SUPPORT / 'render_owner.cpp',
                             ROOT / 'libs/drape_frontend/engine_context.cpp',
                             ROOT / 'libs/drape_frontend/tile_info.cpp',
                             ROOT / 'libs/drape_frontend/message_queue.cpp'])

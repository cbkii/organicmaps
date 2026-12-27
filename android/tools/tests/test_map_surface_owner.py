"""Exercise SDK Map.java with Android types and the native single-engine boundary replaced."""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

SDK = Path(__file__).resolve().parents[2] / 'sdk/src/main/java/app/organicmaps/sdk'


def java_source(name):
    return re.sub(r'^(?:package|import) .*?;\n', '', (SDK / name).read_text(), flags=re.M)


@unittest.skipUnless(shutil.which('javac') and shutil.which('java'), 'requires JDK')
class MapSurfaceOwnerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.work = Path(tmp.name)
        methods = {
            'nativeIsEngineCreated': 'return engine;',
            'nativeCreateEngine': 'engine = attached = true; return true;',
            'nativeAttachSurface': 'if (attached) ++overlaps; return attached = allowAttach;',
            'nativeDetachSurface': 'assert attached; attached = false; ++detaches;',
            'nativeDestroySurfaceOnDetach': 'return true;',
            'nativeSurfaceChanged': 'assert attached; ++resizes;',
            'nativeSetPresentationListener': 'observer = listener; return true;',
            'nativeSetRenderingInitializationFinishedListener': 'initialization = listener;',
            'nativePauseSurfaceRendering': '++pauses;',
            'nativeResumeSurfaceRendering': '++resumes;',
            'nativeApplyWidgets': 'widgets.add(mask);',
            'nativeCleanWidgets': 'mask = 0;',
            'nativeSetupWidget': 'mask |= widget;',
        }

        def stub(match):
            result, name, args = match.groups()
            return 'private static ' + result + ' ' + name + args + ' { ' + methods.get(name, '') + ' }'

        source = re.sub(r'private static native (\w+) (\w+)(\([^;]*?\));', stub, java_source('Map.java'))
        source = source[:source.rindex('}')] + '''
  static MapRenderingListener observer, initialization;
  static boolean engine, attached, allowAttach = true;
  static int detaches, pauses, resumes, resizes, overlaps, mask;
  static final java.util.List<Integer> widgets = new java.util.ArrayList<>();
}
'''
        (cls.work / 'Map.java').write_text(source)
        (cls.work / 'MapController.java').write_text(java_source('MapController.java'))
        (cls.work / 'MapRenderingListener.java').write_text(java_source('MapRenderingListener.java'))
        (cls.work / 'Harness.java').write_text('''
@interface NonNull {} @interface Nullable {} @interface VisibleForTesting {} @interface Keep {}
record Context() {}
record Rect(int width, int height) {}
record Surface(boolean isValid) {}
class MotionEvent {
  int getPointerCount(){return 1;} int getPointerId(int i){return i;}
  float getX(){return 0;} float getY(){return 0;} float getX(int i){return 0;} float getY(int i){return 0;}
}
enum DisplayType { Device, Car }
class LocationHelper { boolean isInFirstRun(){return false;} void onExitFromFirstRun(){} }
class Assert { static void debug(boolean value, String reason){assert value : reason;} }
class Logger { static void d(String... msg){} }
interface LifecycleOwner {}
interface DefaultLifecycleObserver {
  void onStart(LifecycleOwner owner); void onResume(LifecycleOwner owner);
  void onPause(LifecycleOwner owner); void onStop(LifecycleOwner owner); void onDestroy(LifecycleOwner owner);
}
class MapView {
  final Map map;
  int recoveries;
  MapView(Map m) {map=m;}
  Map getMap(){return map;}
  Context getContext(){return new Context();}
  boolean recoverSurfaceAttachment(){
    ++recoveries;
    map.onSurfaceDestroyed(true);
    map.onSurfaceCreated(getContext(), new Surface(true), new Rect(800,400), 160);
    map.onSurfaceChanged(getContext(), new Surface(true), new Rect(800,400), false);
    return map.hasReadySurface();
  }
}
class Config { static int getVersionCode(){return 1;} }
class ROMUtils { static boolean isCustomROM(){return false;} }
class R { static class dimen {
  static int nav_frame_padding, margin_compass, margin_compass_top, margin_base, ruler_additional_offset, margin_ruler;
} }
class Utils { static int dimen(Context c, int id){return 2;} }
class UiThread {
  static final java.util.List<Runnable> queue = new java.util.ArrayList<>();
  static void runLater(Runnable work){queue.add(work);}
  static void flush(){queue.forEach(Runnable::run); queue.clear();}
}
class Harness implements MapRenderingListener {
  final Map map;
  final MapController controller;
  final Context context = new Context();
  final Surface surface = new Surface(true);
  final Rect rect = new Rect(800,400);
  int frames;
  Harness(DisplayType type) {
    map = new Map(type);
    controller = new MapController(new MapView(map), new LocationHelper(), this, null, false);
    controller.onStart(null);
  }
  public void onRenderingPresentationChanged(boolean ready, long generation){ ++frames; }
  void attach(){
    map.onSurfaceCreated(context, surface, rect, 160);
    map.onSurfaceChanged(context, surface, rect, true);
    controller.onResume(null);
  }
  public static void main(String[] args) {
    Harness a = new Harness(DisplayType.valueOf(args[1]));
    a.attach();
    assert a.map.hasReadySurface();
    switch (args[0]) {
      case "listeners" -> {
        Map.observer.onRenderingPresentationChanged(true, 1);
        Harness b = new Harness(DisplayType.Device);
        UiThread.flush();
        assert a.frames == 0 : "queued callback reached displaced host";
        a.map.onSurfaceDestroyed(true);
        b.attach();
        a.map.onStop();
        assert Map.initialization == b && Map.observer != null : "late stop cleared new registration";
        Map.observer.onRenderingPresentationChanged(true, 2);
        UiThread.flush();
        assert b.frames == 1;
        b.map.onStop();
        assert Map.initialization == null && Map.observer == null;
      }
      case "return" -> {
        Harness b = new Harness(DisplayType.Device);
        b.map.onStop();
        a.map.onResume();
        assert Map.initialization == a && Map.observer != null : "resumed host lost observation";
        Map.observer.onRenderingPresentationChanged(true, 3);
        UiThread.flush();
        assert a.frames == 1;
      }
      case "transfer" -> {
        Harness b = new Harness(DisplayType.Device);
        b.attach();
        assert a.map.needsSurfaceRestore() && !b.map.needsSurfaceRestore();
        Map.widgets.clear();
        a.map.updateBottomWidgetsOffset(a.context, 2, 3);
        a.map.updateCompassOffset(a.context, 1, 2, true);
        assert Map.widgets.isEmpty() : "stale window published offsets";
        assert Map.overlaps == 0 : "new surface attached over live EGL window";
        assert !a.map.hasReadySurface() && b.map.hasReadySurface();
        int changes = Map.resizes;
        a.map.onPause();
        a.map.onSurfaceChanged(a.context, a.surface, new Rect(640,300), false);
        a.map.onSurfaceDestroyed(false);
        a.map.onStop();
        assert Map.pauses == 0 && Map.resizes == changes;
        assert !a.map.needsSurfaceRestore();
        assert Map.detaches == 1 && Map.attached && b.map.hasReadySurface();
        b.map.onSurfaceDestroyed(false);
        assert Map.detaches == 2 && !Map.attached;
      }
      case "late" -> {
        a.map.onSurfaceDestroyed(true);
        Harness b = new Harness(DisplayType.Device);
        b.attach();
        a.map.onSurfaceCreated(a.context, a.surface, a.rect, 160);
        a.map.onSurfaceChanged(a.context, a.surface, a.rect, true);
        assert !a.controller.hasReadySurface() && b.controller.hasReadySurface();
        assert Map.detaches == 1 && Map.overlaps == 0;
        a.map.onStop();
        a.map.onSurfaceDestroyed(false);
        assert Map.initialization == b && Map.observer != null;
        assert Map.detaches == 1 && Map.attached;
      }
      case "retained" -> {
        Harness b = new Harness(DisplayType.Device);
        b.attach();
        assert a.map.needsSurfaceRestore();
        b.map.onSurfaceDestroyed(false);
        b.map.onStop();
        a.controller.onResume(null);
        assert a.controller.getView().recoveries == 1;
        a.controller.onResume(null);
        assert a.controller.getView().recoveries == 1;
        assert a.map.hasReadySurface() && !a.map.needsSurfaceRestore();
        assert Map.detaches == 2 && Map.overlaps == 0;
        a.map.onSurfaceDestroyed(true);
        Map.allowAttach = false;
        a.attach();
        assert !a.map.hasReadySurface() && !a.map.needsSurfaceRestore();
      }
      case "widgets" -> {
        Map.widgets.clear();
        a.map.onSurfaceChanged(a.context, a.surface, new Rect(640,300), false);
        assert Map.widgets.equals(java.util.List.of(15)) : "partial widget geometry " + Map.widgets;
        Map.widgets.clear();
        a.map.updateBottomWidgetsOffset(a.context, 11, 7);
        assert Map.widgets.equals(java.util.List.of(15)) : "bottom widget applies " + Map.widgets;
      }
      default -> throw new AssertionError();
    }
  }
}
''')
        subprocess.run(['javac', 'Map.java', 'MapController.java', 'MapRenderingListener.java', 'Harness.java'],
                       cwd=cls.work, check=True, timeout=60)

    def replay(self, case, display='Device'):
        subprocess.run(['java', '-ea', 'Harness', case, display], cwd=self.work, check=True, timeout=15)

    def test_prior_host_cannot_clear_or_receive_successor_callbacks(self):
        self.replay('listeners')

    def test_resumed_host_recovers_observation_without_restart(self):
        self.replay('return')

    def test_window_handoff_before_previous_surface_destroyed(self):
        self.replay('transfer')

    def test_late_create_does_not_take_back_the_engine(self):
        self.replay('late')

    def test_displaced_holder_can_return_but_failed_attachment_is_not_retried(self):
        self.replay('retained')

    def test_widget_layout_is_published_once_and_complete(self):
        for display in ('Device', 'Car'):
            with self.subTest(display=display):
                self.replay('widgets', display)

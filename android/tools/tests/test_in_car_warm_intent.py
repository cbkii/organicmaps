"""Exercise MwmActivity's warm delivery callbacks with a detached map surface."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]
ACTIVITY = ROOT / 'android/app/src/main/java/app/organicmaps/MwmActivity.java'
SDK = ROOT / 'android/sdk/src/main/java/app/organicmaps/sdk'


class WarmIntentTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which('java') and shutil.which('javac'), 'requires JDK')
    def test_route_waits_for_surface_and_foreground_in_either_order(self):
        version = subprocess.run(['javac', '-version'], capture_output=True, text=True, timeout=10)
        if version.returncode or not version.stdout.startswith('javac ') or int(version.stdout.split()[1].split('.')[0]) < 17:
            self.skipTest('requires Java 17')
        activity = ACTIVITY.read_text()
        sdk_map = (SDK / 'Map.java').read_text()
        controller = (SDK / 'MapController.java').read_text()

        def method(signature, source=activity):
            start = source.index('  ' + signature)
            return source[start:source.index('\n  }', start) + 4]

        # Keep the production consume-once claim, replacing downstream Android
        # processors with a record of the payload that actually reached them.
        claim = method('private void processIntent()').split('    final long categoryId')[0]
        init = method('public void onRenderingInitializationFinished()')
        delivery = init[init.index('    mRenderingInitialized = true;'):init.index('    migrateOAuthCredentials();')]
        callbacks = [method('protected void onNewIntent('), method('public void onRenderingRestored()'),
                     method('protected void onResumeFragments()'), method('private void processPendingInCarIntent()')]
        surface = [method('public void onSurfaceDestroyed(', sdk_map),
                   method('public void onSurfaceChanged(', sdk_map),
                   method('static boolean shouldApplySurfaceChange(', sdk_map),
                   method('public boolean isContextCreated()', sdk_map),
                   method('boolean hasReadySurface()', sdk_map)]
        rendering = [method('public boolean isRenderingActive()', controller),
                     method('public boolean hasReadySurface()', controller)]
        with tempfile.TemporaryDirectory() as tmp:
            harness = Path(tmp) / 'Warm.java'
            harness.write_text('''
record Intent(int id, boolean consumed) {}
class Base {
  protected void onNewIntent(Intent intent) {}
  protected void onResumeFragments() {}
}
class Warm extends Base {
  static class BuildConfig { static boolean IS_IN_CAR = true; }
  static class Map {
    static boolean isEngineCreated() { return true; }
    final Object mHost = new Object();
    static Object sSurfaceOwner;
    boolean mSurfaceCreated, mSurfaceAvailable, mRequireResize, retainContext;
    long mPresentationOwner;
    final String TAG = "Map";
    static class Logger { static void d(String tag, String msg) {} }
    record Context() {}
    record Surface(boolean isValid) {}
    record Rect(int width, int height) {}
    int mLastAppliedSurfaceWidth, mLastAppliedSurfaceHeight;
    Warm mMapRenderingListener;
    void setupWidgets(Context context, int w, int h) {}
    void nativeSurfaceChanged(Surface surface, int w, int h) {}
    void nativeApplyWidgets() {}
    void nativeDetachSurface(boolean destroy) {}
    boolean nativeDestroySurfaceOnDetach() { return !retainContext; }
''' + '\n'.join(surface) + '''
  }
  void onRenderingDetached() {}
  final Map mMap = new Map();
''' + '\n'.join(rendering) + '''
  static class RoutingController {
    static RoutingController get() { return new RoutingController(); }
    void restore(Warm owner) {}
  }
  void reconcileRouteLayout() {}
  boolean mInCarFragmentsResumed;
  final Warm mMapController = this;
  boolean finishing, mIntentConsumed, mRenderingInitialized = true;
  boolean isFinishing() { return finishing; }
  boolean isDestroyed() { return false; }
  void notifyInCarRenderingCreated() {}
  void cancelInCarNavigationCountdown() {}
  void logLocationPromptState(String where, String why) {}
  Intent current;
  void setIntent(Intent intent) { current = intent; }
  Intent getIntent() { return current; }
  boolean isIntentConsumed(Object state, Intent intent) { return intent.consumed(); }
  final java.util.List<Integer> sent = new java.util.ArrayList<>();
''' + claim + '''
    sent.add(intent.id());
  }
''' + '\n'.join(callbacks).replace('app.organicmaps.incar.', '') + '''
  void initialized() {
''' + delivery + '''
  }
  void resume() { onResumeFragments(); }
  void attach() {
    Map.sSurfaceOwner = mMap.mHost;
    mMap.mSurfaceCreated = mMap.mSurfaceAvailable = true;
    mMap.mRequireResize = true;
  }
  void resize(boolean valid, int width) {
    mMap.mMapRenderingListener = this;
    mMap.onSurfaceChanged(new Map.Context(), new Map.Surface(valid), new Map.Rect(width, 320), true);
  }
  void restore() { attach(); resize(true, 640); }
  void expect(Integer... ids) {
    if (!sent.equals(java.util.List.of(ids))) throw new AssertionError("dispatched " + sent);
  }
  public static void main(String[] args) {
    for (boolean firstSurface : new boolean[]{false, true}) {
      Warm w = new Warm();
      w.onNewIntent(new Intent(1, false));
      if (firstSurface) w.restore(); else w.resume();
      w.expect();
      if (firstSurface) w.resume(); else w.restore();
      w.expect(1);
      w.restore(); w.resume(); w.expect(1);
      w.onNewIntent(new Intent(2, true)); w.restore(); w.expect(1);
      w.onNewIntent(new Intent(3, false)); w.restore(); w.expect(1, 3);
    }
    // A Vulkan context can survive losing its surface. For both backends,
    // reattachment also precedes the first valid resize callback.
    for (boolean retained : new boolean[]{true, false}) {
      Warm back = new Warm();
      back.restore();
      back.mMap.retainContext = retained;
      back.mMap.onSurfaceDestroyed(false);
      if (back.isRenderingActive() != retained) throw new AssertionError("context lifetime");
      back.onNewIntent(new Intent(6, false));
      back.resume(); back.expect();
      back.attach(); back.resume(); back.expect();
      back.resize(false, 640); back.resume(); back.expect();
      back.resize(true, 0); back.resume(); back.expect();
      back.resize(true, 640); back.expect(6);
      back.restore(); back.expect(6);
      back.mMap.onSurfaceDestroyed(true);
      back.onNewIntent(new Intent(7, false)); back.expect(6);
      back.restore(); back.expect(6, 7);
    }
    Warm early = new Warm();
    early.restore();
    early.onNewIntent(new Intent(1, false));
    early.expect();
    early.resume(); early.expect(1);
    Warm replaced = new Warm();
    replaced.onNewIntent(new Intent(1, false));
    replaced.onNewIntent(new Intent(2, false));
    replaced.resume(); replaced.restore(); replaced.expect(2);
    Warm closing = new Warm();
    closing.onNewIntent(new Intent(4, false));
    closing.finishing = true;
    closing.resume(); closing.restore(); closing.expect();
    Warm cold = new Warm();
    cold.mRenderingInitialized = false;
    cold.setIntent(new Intent(5, false));
    cold.resume(); cold.restore(); cold.expect();
    cold.initialized(); cold.resume(); cold.expect(5);
    Warm raced = new Warm();
    raced.mRenderingInitialized = false;
    raced.setIntent(new Intent(8, false));
    raced.initialized(); raced.expect();
    raced.resume(); raced.expect();
    raced.restore(); raced.expect(8);
    BuildConfig.IS_IN_CAR = false;
    Warm mobile = new Warm();
    mobile.restore(); mobile.onNewIntent(new Intent(9, false)); mobile.expect(9);
  }
}
class InCarCompactStartupState {
  static final InCarCompactStartupState INSTANCE = new InCarCompactStartupState();
  void attached(int instance, boolean attached) {}
}
class InCarCompactStartupProvider { static void changed(Object owner) {} }
''')
            subprocess.run(['javac', '--release', '17', str(harness)], check=True, timeout=30)
            subprocess.run(['java', '-cp', tmp, 'Warm'], check=True, timeout=10)

"""Exercise MwmActivity's warm delivery callbacks with a detached map surface."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]
ACTIVITY = ROOT / 'android/app/src/main/java/app/organicmaps/MwmActivity.java'


class WarmIntentTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which('java') and shutil.which('javac'), 'requires JDK')
    def test_route_waits_for_surface_and_foreground_in_either_order(self):
        source = ACTIVITY.read_text()

        def method(signature):
            start = source.index('  ' + signature)
            return source[start:source.index('\n  }', start) + 4]

        # Keep the production consume-once claim, replacing downstream Android
        # processors with a record of the payload that actually reached them.
        claim = method('private void processIntent()').split('    final long categoryId')[0]
        callbacks = [method('protected void onNewIntent('), method('public void onRenderingRestored()'),
                     method('protected void onResumeFragments()'), method('private void processPendingInCarIntent()')]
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
  static class Map { static boolean isEngineCreated() { return true; } }
  static class RoutingController {
    static RoutingController get() { return new RoutingController(); }
    void restore() {}
  }
  boolean mInCarFragmentsResumed;
  final Warm mMapController = this;
  boolean active, finishing, mIntentConsumed, mRenderingInitialized = true;
  boolean isRenderingActive() { return active; }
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
  void resume() { onResumeFragments(); }
  void restore() { active = true; onRenderingRestored(); }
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

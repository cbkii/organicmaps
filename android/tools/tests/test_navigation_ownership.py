"""Exercise real route transitions, service admission and resumed map UI with host boundaries."""
from pathlib import Path
import unittest

from test_navigation_audio import run_probe


ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / 'app/src/main/java/app/organicmaps'


def method(source, signature):
    start = source.index('  ' + signature)
    return source[start:source.index('\n  }', start) + 4]


class NavigationOwnershipTest(unittest.TestCase):
    def test_route_owns_guidance_through_detachment_and_rejection(self):
        app = (APP / 'MwmApplication.java').read_text()
        activity = (APP / 'MwmActivity.java').read_text()
        service = (ROOT / 'libs/routing/src/main/java/app/organicmaps/routing/NavigationService.java').read_text()
        screens = ROOT / 'libs/car/src/main/java/app/organicmaps/car/screens'
        for source in (activity, (screens / 'NavigationScreen.java').read_text()):
            self.assertNotIn('NavigationService.stopService(', source)
        start = app.index('    RoutingController.get().addNavigationStateListener(')
        registration = app[start:app.index('\n    });', start) + 8]
        run_probe({'Probe.java': '''
import java.util.function.Consumer;

class Context {
  int stops;
  void stopService(Intent command) { ++stops; }
}
record Intent(Context context, Class<?> type) {}
public class Probe extends Context {
  @interface NonNull {}
  static class Logger {static void w(String tag, String text, Exception error) {}}
  static class LocationUtils {
    static boolean fine;
    static boolean checkFineLocationPermission(Context ctx) {return fine;}
  }
  static class RoutingController {
    static final RoutingController INSTANCE = new RoutingController();
    static RoutingController get() {return INSTANCE;}
    boolean active, planning;
    Consumer<Boolean> listener;
    void addNavigationStateListener(Consumer<Boolean> c) {listener = c;}
    boolean isNavigating() {return active;}
    boolean isPlanning() {return planning;}
    void transition(boolean state) {active = state; listener.accept(state);}
  }
  static class ContextCompat {
    static int requests;
    static RuntimeException rejection;
    static void startForegroundService(Context context, Intent command) {
      ++requests;
      if (rejection != null) throw rejection;
    }
  }
  static class NavigationService {
    static final String TAG = "Service";
    static boolean sStartRequested;
''' + method(service, 'public static void startForegroundService(') +
                    method(service, 'public static void stopService(') + '''
  }
  int reconciled;
  void onNavigationOrRecordingStopped() {++reconciled;}
  Probe() {
''' + registration + '''
  }
  static class MapButtonsController {enum LayoutMode { regular, planning, navigation }}
  final Probe mMapButtonsViewModel = this;
  MapButtonsController.LayoutMode layout = MapButtonsController.LayoutMode.regular;
  Probe getLayoutMode() {return this;}
  MapButtonsController.LayoutMode getValue() {return layout;}
  boolean mRenderingInitialized = true;
  boolean isFinishing(){return false;}
  boolean isDestroyed(){return false;}
  void restoreRoutingUI(MapButtonsController.LayoutMode mode){layout = mode;}
  void onResetToPlanningState(){layout = MapButtonsController.LayoutMode.planning;}
  void onNavigationCancelled(){layout = MapButtonsController.LayoutMode.regular;}
''' + method(app, 'private void ensureNavigationService(') +
                    method(activity, 'private void reconcileRouteLayout(') + '''
  public static void main(String[] args) {
    Probe p = new Probe();
    RoutingController r = RoutingController.get();
    r.transition(true);
    if (ContextCompat.requests != 0) throw new AssertionError("permission bypass");
    LocationUtils.fine = true;
    ContextCompat.rejection = new IllegalStateException();
    p.ensureNavigationService();
    ContextCompat.rejection = new SecurityException();
    p.ensureNavigationService();
    if (NavigationService.sStartRequested || ContextCompat.requests != 2)
      throw new AssertionError("rejection treated as running");
    ContextCompat.rejection = null;
    p.ensureNavigationService();
    p.ensureNavigationService();
    NavigationService.startForegroundService(p);
    p.reconcileRouteLayout();
    if (!NavigationService.sStartRequested || ContextCompat.requests != 3 ||
        p.layout != MapButtonsController.LayoutMode.navigation)
      throw new AssertionError("host replacement duplicated or lost guidance");
    r.planning = true;
    r.transition(false);
    p.reconcileRouteLayout();
    NavigationService.startForegroundService(p);
    if (p.stops != 1 || p.reconciled != 1 || ContextCompat.requests != 3 ||
        p.layout != MapButtonsController.LayoutMode.planning)
      throw new AssertionError("detached return to planning");
    r.planning = false;
    r.transition(true);
    p.reconcileRouteLayout();
    r.transition(false);
    p.reconcileRouteLayout();
    if (p.stops != 2 || ContextCompat.requests != 4 || p.layout != MapButtonsController.LayoutMode.regular)
      throw new AssertionError("new route or cancellation");
  }
}
'''}, 'Probe')

"""Run the map's status-bar decisions through cold and warm window transitions."""
from pathlib import Path
import subprocess
import tempfile
import unittest

from test_compact_startup import has_compiler


SOURCE = Path(__file__).resolve().parents[2] / 'app/src/main/java/app/organicmaps/MwmActivity.java'


class StatusBarTest(unittest.TestCase):
    @unittest.skipUnless(has_compiler(), 'Java 17 compiler unavailable')
    def test_windowed_map_does_not_request_dark_icons_over_the_hosts_black_bar(self):
        source = SOURCE.read_text()
        appearance = source[source.index('  protected SystemBarStyle getStatusBarStyle()'):
                            source.index('  private void updateViewsInsets()')]
        start = source.index('  public void onMultiWindowModeChanged(')
        transition = source[start:source.index('\n  }', start) + 4]
        harness = """
class Base {void onMultiWindowModeChanged(boolean mode, Configuration c) {multi = mode;} boolean multi;}
class Configuration {}
class MwmActivity extends Base {
  static class BuildConfig {static boolean IS_IN_CAR = true;}
  static class Build {static class VERSION {static int SDK_INT=29;} static class VERSION_CODES {static int N=24;}}
  static class Color {static final int TRANSPARENT=0;}
  enum SystemBarStyle {
    AUTO, DARK;
    static SystemBarStyle auto(int a, int b){return AUTO;}
    static SystemBarStyle dark(int a){return DARK;}
  }
  static boolean night, planning;
  boolean light;
  Object mMapButtonsViewModel = new Object();
  void cancelInCarNavigationCountdown(){}
  boolean isInMultiWindowMode(){if (Build.VERSION.SDK_INT<24) throw new AssertionError("unsupported"); return multi;}
  static class ThemeUtils {static boolean isDarkTheme(MwmActivity a){return night;}}
  static class UiUtils {static void setLightStatusBar(MwmActivity a, boolean value){a.light=value;}}
  static class RoutingController {
    static RoutingController get(){return new RoutingController();}
    boolean isPlanning(){return planning;}
  }
  enum ChoosePositionMode {None, Editor; static ChoosePositionMode current=None; static ChoosePositionMode get(){return current;}}
""" + appearance + transition + """
  void check(boolean expected, String step){if(light!=expected) throw new AssertionError(step);}
  public static void main(String[] args) {
    var a=new MwmActivity();
    a.multi=true;
    a.refreshLightStatusBar();
    a.check(false, "daytime compact refresh");
    if (a.getStatusBarStyle()!=SystemBarStyle.DARK) throw new AssertionError("cold compact window");
    a.onMultiWindowModeChanged(false,new Configuration());
    a.check(true, "warm fullscreen");
    if (a.getStatusBarStyle()!=SystemBarStyle.AUTO) throw new AssertionError("fullscreen startup");
    a.onMultiWindowModeChanged(true,new Configuration());
    a.check(false,"warm HOME");
    night=true;
    a.onMultiWindowModeChanged(false,new Configuration());
    a.check(false,"night fullscreen");
    night=false; planning=true; a.refreshLightStatusBar(); a.check(false,"planning");
    planning=false; ChoosePositionMode.current=ChoosePositionMode.Editor;
    a.refreshLightStatusBar(); a.check(false,"position picker");
    ChoosePositionMode.current=ChoosePositionMode.None;
    a.multi=true; BuildConfig.IS_IN_CAR=false;
    a.refreshLightStatusBar(); a.check(true,"ordinary flavour");
    BuildConfig.IS_IN_CAR=true; Build.VERSION.SDK_INT=23;
    a.refreshLightStatusBar(); a.check(true,"no multiwindow API");
  }
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'MwmActivity.java'
            path.write_text(harness)
            subprocess.run(['java', '-m', 'jdk.compiler/com.sun.tools.javac.Main', str(path)], check=True, timeout=30)
            subprocess.run(['java', '-cp', tmp, 'MwmActivity'], check=True, timeout=10)

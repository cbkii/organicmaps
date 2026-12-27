"""Exercise the real controller at the route-mark, listener and presentation boundaries."""
from pathlib import Path
import subprocess
import tempfile
import unittest

from test_compact_startup import has_compiler


ANDROID = Path(__file__).resolve().parents[2]
SDK = ANDROID / 'sdk/src/main/java/app/organicmaps/sdk'


def source(name):
    return (SDK / (name + '.java')).read_text()


def method(code, name):
    begin=code.index('  '+name)
    return code[begin:code.index('\n  }',begin)+4]


controller = source('routing/RoutingController')
point = source('bookmarks/data/MapObject')
methods = '\n'.join(method(controller, signature) for signature in [
        'private void processRoutingEvent()',
        'private boolean isDrivingOptionsBuildError()',
        'public boolean setStartPoint(',
        'public boolean setEndPoint(',
        'private boolean setStartPointInternal(',
        'private boolean setEndPointInternal(',
        'private void setPointsInternal(',
        'public void checkAndBuildRoute()',
        'public void attach(',
        'public void detach(',
        'public void restore(',
        'public void onSaveState(',
        'private void startNavigation()'])
listener=controller[controller.index('  private final RoutingListener mRoutingListener'):controller.index('  private void onBuiltRoute()')]
PROBE = '''public class RouteProbe {
  @interface Nullable {} @interface NonNull {} @interface MainThread {}
  static final String TAG="routing";
  static class Logger {static void d(String a,String b){}}
  static class MapObject {
    int mMapObjectType=1; String mTitle, mSubtitle=""; double mLat,mLon;
    MapObject(String name){mTitle=name; mLat=mLon=name.charAt(0);}
    public String toString(){return mTitle;}
'''+method(point,'public boolean sameAs(')+method(point,'public static boolean same(')+'''
  }
  enum RouteMarkType {Start,Finish}
  enum BuildState {NONE,BUILT,ERROR}
  static class RoutingOptions {static boolean hasAnyOptions(){return true;}}
''' + source('routing/ResultCodes').split(';',1)[1] + '''
  interface RoutingListener {void onRoutingEvent(int code,String[] missing);}
  static class Container {
    int warnings,menu,navigationStarts; Runnable onShow=()->{};
    void onDrivingOptionsWarning(){warnings++;}
    void onDrivingOptionsBuildError(){}
    void onCommonBuildError(int result,String[] missing){}
    void updateMenu(){menu++;}
    void showNavigation(boolean show){onShow.run();}
    void showRoutePlan(boolean show,Runnable done){if(done!=null)done.run();}
    void onNavigationStarted(){navigationStarts++;}
  }
  int mLastResultCode,mLastBuildProgress;
  String[] mLastMissingMaps;
  boolean mContainsCachedResult,mHasContainerSavedState;
  Container mContainer;
  boolean isRulerRouterType(){return false;} boolean isWaitingPoiPick(){return false;}
  boolean isPlanning(){return false;} boolean isNavigating(){return true;} boolean isBuilt(){return true;}
  void onBuiltRoute(){} void updatePlan(){} void setBuildState(BuildState b){}
  void updateProgress(){} void showRoutePlan(){} void finalizePendingPoiPick(){}
  MapObject start,end; int writes,builds;
  RouteProbe(MapObject a,MapObject b){start=a;end=b;}
  MapObject getStartPoint(){return start;}
  MapObject getEndPoint(){return end;}
  void addRoutePoint(RouteMarkType type, MapObject value){writes++; if(type==RouteMarkType.Start)start=value;else end=value;}
  void build(){builds++;}
'''+listener+methods+'''
  static void endpoint(String label,boolean setStart,MapObject a,MapObject b,MapObject point,String observed){
    RouteProbe r=new RouteProbe(a,b);
    boolean result=setStart?r.setStartPoint(point):r.setEndPoint(point);
    String status=result+" "+r.start+"->"+r.end+" writes="+r.writes+" builds="+r.builds;

    if(!status.equals(observed))throw new AssertionError(label + " expected " + observed + " but got " + status);
  }
  public static void main(String[] args){
    MapObject a=new MapObject("A"),b=new MapObject("B"),c=new MapObject("C");
    endpoint("same_start",true,a,b,new MapObject("A"),"false A->B writes=0 builds=0");
    endpoint("same_end",false,a,b,new MapObject("B"),"false A->B writes=0 builds=0");
    endpoint("missing_end_select_only",false,a,null,a,"false A->null writes=0 builds=0");
    endpoint("missing_start_select_only",true,null,b,b,"false null->B writes=0 builds=0");
    endpoint("swap_from_end",false,a,b,a,"true B->A writes=2 builds=1");
    endpoint("swap_from_start",true,a,b,b,"true B->A writes=2 builds=1");
    endpoint("new_end",false,a,b,c,"true A->C writes=2 builds=1");
    for(int i=0;i<4;i++){
      RouteProbe r=new RouteProbe(a,b);
      Container host=new Container(); r.attach(host); int code=new int[]{ResultCodes.NO_ERROR,ResultCodes.HAS_WARNINGS,ResultCodes.CANCELLED,ResultCodes.NEED_MORE_MAPS}[i]; r.mRoutingListener.onRoutingEvent(code,null);
        if(host.warnings!=(i==1?1:0))throw new AssertionError("warning behavior changed");
    }
    RouteProbe r=new RouteProbe(a,b);
    Container old=new Container(),current=new Container();
    r.attach(old);r.attach(current);
    r.onSaveState(old);r.detach(old);
    if(r.mContainer!=current||r.mHasContainerSavedState)throw new AssertionError("stale detach");
    old.onShow=()->r.attach(current);
    r.attach(old);r.startNavigation();
    if(current.navigationStarts!=0)throw new AssertionError("stale navigation start");
    r.onSaveState(current);
    r.mRoutingListener.onRoutingEvent(ResultCodes.HAS_WARNINGS,null);
    if(current.warnings!=0)throw new AssertionError("warned after save");
    r.restore(old);
    if(current.warnings!=0)throw new AssertionError("old host delivered cached warning");
    r.restore(current);
    r.restore(current);
    if(current.warnings!=1)throw new AssertionError("warning must arrive once");
    r.onSaveState(current);
    r.mRoutingListener.onRoutingEvent(ResultCodes.HAS_WARNINGS,null);
    Container next = new Container();
    current.onShow=()->r.attach(next);
    r.restore(current);
    if(next.menu!=0 || next.warnings!=0)throw new AssertionError("reentrant restore");
    r.restore(next);
    if(next.warnings!=1)throw new AssertionError("replacement did not get warning");
  }
}
'''


class RouteDeliveryTest(unittest.TestCase):
    @unittest.skipUnless(has_compiler(), 'Java 17 compiler unavailable')
    def test_save_failure_allows_retry(self):
        menu = ANDROID / 'app/src/main/java/app/organicmaps/routing/RoutingBottomMenuController.java'
        probe = '''public class SaveProbe {
  static class Framework {
    static int calls;
    static boolean nativeSaveRoute(){return ++calls == 2;}
    static void nativeRouteRemoveElevationActivePoint(){}
  }
  static class RoutingController {
    static final RoutingController instance = new RoutingController();
    static RoutingController get(){return instance;}
    boolean built, saved;
    boolean isBuilt(){return built;}
    void setRouteSaved(){saved=true;}
  }
  static class R {static class string {static int route_save_failed;}}
  static class Toast {
    static int shown, LENGTH_SHORT;
    static Toast makeText(Object c,int id,int d){return new Toast();}
    void show(){shown++;}
  }
  Object mContext;
  SaveProbe mRouteElevationChartController = this;
  void clearSelection(){}
  boolean enabled=true;
  void setSaveButtonEnabled(boolean enable){enabled=enable;}
''' + method(menu.read_text(), 'private void saveRoute()') + '''
  public static void main(String[] args){
    var menu = new SaveProbe();
    var route = RoutingController.get();
    menu.saveRoute();
    if(Framework.calls!=0 || Toast.shown!=0)throw new AssertionError("no route");
    route.built=true;
    menu.saveRoute();
    if(route.saved || !menu.enabled || Toast.shown!=1)throw new AssertionError("failed save");
    menu.saveRoute();
    if(!route.saved || menu.enabled || Toast.shown!=1)throw new AssertionError("retry");
  }
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            harness = Path(tmp) / 'SaveProbe.java'
            harness.write_text(probe)
            subprocess.run(['javac', '--release', '17', str(harness)], check=True, timeout=30)
            subprocess.run(['java', '-cp', tmp, 'SaveProbe'], check=True, timeout=10)

    @unittest.skipUnless(has_compiler(), 'Java 17 compiler unavailable')
    def test_edits_warnings_and_host_handoffs(self):
        with tempfile.TemporaryDirectory() as tmp:
            harness = Path(tmp) / 'RouteProbe.java'
            harness.write_text(PROBE)
            subprocess.run(['javac', '--release', '17', str(harness)], check=True, timeout=30)
            subprocess.run(['java', '-cp', tmp, 'RouteProbe'], check=True, timeout=10)

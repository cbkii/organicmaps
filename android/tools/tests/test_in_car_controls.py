"""Mutation tests for menu checks that missed InCar overlay failures."""
import importlib.util
from pathlib import Path
import unittest
import shutil
import subprocess
import tempfile
import re
import xml.etree.ElementTree as ET
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location("controls", ROOT / "android/tools/verify_in_car_location_recording_controls.py")
controls = importlib.util.module_from_spec(spec)
spec.loader.exec_module(controls)

class MenuContractTests(unittest.TestCase):
    def test_routing_bar_blocks_gap_taps_and_uses_a_true_ripple_mask(self):
        res = ROOT / "android/app/src/main/res"
        android = "{http://schemas.android.com/apk/res/android}"
        for layout in ("layout", "layout-land"):
            sheet = ET.parse(res / layout / "routing_bottom_sheet.xml")
            bar, = [node for node in sheet.iter()
                    if node.get(android + "id") == "@+id/routing_bottom_buttons"]
            self.assertEqual("true", bar.get(android + "clickable"))
            self.assertEqual("false", bar.get(android + "focusable"))
            self.assertEqual("no", bar.get(android + "importantForAccessibility"))
        button = ET.parse(res / "drawable/button_accent.xml")
        mask, = [item for item in button.iter("item")
                 if item.get(android + "drawable") == "@drawable/ripple_mask"]
        self.assertEqual("@android:id/mask", mask.get(android + "id"))

    def test_production_road_matcher_and_parking_departure_boundaries(self):
        compiler = shutil.which("c++") or shutil.which("g++")
        if not compiler:
            self.skipTest("C++ compiler unavailable")
        def without_local_includes(path):
            return re.sub(r'^#include "[^"\n]+"\n|^#pragma once\n', '', controls.read(path), flags=re.M)
        session = controls.read("libs/routing/routing_session_free_driving.cpp")
        start = session.index("  bool const plausiblePublicRoad =")
        predicate = session[start:session.index(";", start) + 1]
        source = r'''
#include <cassert>
namespace m2 { struct PointD { double x=0,y=0; }; }
namespace location { struct GpsInfo {
 double m_horizontalAccuracy=5,m_speed=1,m_speedAccuracy=-1,m_bearing=-1,m_bearingAccuracy=-1;
 bool HasSpeed() const { return m_speed>=0; }
 bool HasSpeedAccuracy() const { return m_speedAccuracy>=0; }
 bool HasBearing() const { return m_bearing>=0; }
 bool HasBearingAccuracy() const { return m_bearingAccuracy>=0; }
}; }
''' + without_local_includes("libs/routing/free_driving_road_snap_policy.hpp") + without_local_includes(
    "libs/routing/free_driving_road_matcher.hpp") + without_local_includes(
    "libs/routing/free_driving_road_matcher.cpp") + r'''
using namespace routing::free_driving_snap;
namespace free_driving_snap = routing::free_driving_snap;
struct Candidate { RoadMetadata m_metadata; RoadRelation m_relation=RoadRelation::Connected; bool acceptable=true; };
bool IsAcceptable(Candidate const & c,location::GpsInfo const &,bool){return c.acceptable;}
bool plausible(Candidate const * current,Candidate const * best,bool bestAcceptable,bool bestParkingAisle){
 int previousValue=1; auto previous=&previousValue; location::GpsInfo policyInfo;
''' + predicate + r'''
 return plausiblePublicRoad;
}
int main() {
 Candidate serviceRoad;
 assert(plausible(&serviceRoad,nullptr,false,false));
 serviceRoad.m_metadata.m_parkingAisle=true;
 assert(!plausible(&serviceRoad,nullptr,false,false));
 Candidate weakConnected;
 assert(plausible(nullptr,&weakConnected,true,false));
 assert(!plausible(nullptr,&weakConnected,true,true));
 assert(!HasConfirmedParkingDepartureFromRoad(true,true,false,false,true,69));
 assert(HasConfirmedParkingDepartureFromRoad(true,true,false,false,true,70));
 assert(!HasConfirmedParkingDepartureFromRoad(true,true,false,false,false,90));
 assert(HasConfirmedParkingDepartureFromRoad(true,true,false,true,false,0));
 assert(HasConfirmedParkingDepartureFromRoad(true,true,true,false,false,0));
 // Accumulated crawl displacement is useful even when each 1Hz step is below 3m.
 assert(HasTrustworthyParkingTurn(true,.6,4,false,1));
 assert(!HasTrustworthyParkingTurn(true,.6,4,true,0));
 assert(!HasTrustworthyParkingTurn(true,.2,4,false,1));
 assert(!HasTrustworthyParkingTurn(true,.6,2,false,1));
 assert(!HasTrustworthyParkingTurn(true,.6,4,false,8));
 assert(RoadDisplayEvidenceIsFresh(100,100,105));
 assert(!RoadDisplayEvidenceIsFresh(100,100,105.001));
 assert(!RoadDisplayEvidenceIsFresh(100,100,99));
 assert(!RoadDisplayEvidenceIsFresh(100,99,101));
 assert(!RoadDisplayEvidenceIsFresh(0,100,101));
 assert(RetainFreshRoadDisplay(MatchState::Road,AccuracyBand::Good,true,false,30,20));
 assert(!RetainFreshRoadDisplay(MatchState::Road,AccuracyBand::Good,false,false,30,20));
 assert(!RetainFreshRoadDisplay(MatchState::Road,AccuracyBand::Good,true,true,30,20));
 assert(!RetainFreshRoadDisplay(MatchState::Road,AccuracyBand::Good,true,false,36,20));
 assert(!RetainFreshRoadDisplay(MatchState::Road,AccuracyBand::Poor,true,false,30,20));
 AreaContext context; FreeDrivingRoadMatcher matcher; MatcherEvidence e;
 e.m_hasBestRoad=e.m_bestAcceptable=e.m_bestStrong=e.m_bestUnambiguous=true;
 e.m_accuracy=AccuracyBand::Good;e.m_candidateToken=1;e.m_deltaSeconds=1;
 e.m_relation=RoadRelation::SameDirectedEdge;
 matcher.Update(e,context);matcher.Update(e,context);
 assert(matcher.GetState()==MatchState::Road);
 context.m_insideParking=true;
 e.m_stationaryHold=true;
 for(int i=0;i<10;i++) {
  e.m_parkingReleaseEligible=HasConfirmedParkingDepartureFromRoad(true,true,false,false,false,90);
  assert(matcher.Update(e,context).m_state==MatchState::Road);
 }
 // Traffic-light stop, then a connected low-speed bend: same road authority survives.
 e.m_stationaryHold=false;e.m_motionEstablished=true;e.m_relation=RoadRelation::Connected;e.m_candidateToken=2;
 assert(matcher.Update(e,context).m_state==MatchState::Road);
 e.m_parkingReleaseEligible=HasConfirmedParkingDepartureFromRoad(true,true,false,false,true,70);
 for(int i=0;i<4;i++)matcher.Update(e,context);
 assert(matcher.GetState()==MatchState::ParkingFree);
 assert(!RetainFreshRoadDisplay(matcher.GetState(),AccuracyBand::Good,true,false,30,20));
 e.m_parkingReleaseEligible=false;e.m_allowFreeStateRoadReacquire=true;e.m_candidateToken=3;
 matcher.Update(e,context);matcher.Update(e,context);
 assert(matcher.GetState()==MatchState::Road);
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "roads.cpp"
            binary = Path(tmp) / "roads"
            src.write_text(source)
            result = subprocess.run([compiler, "-std=c++17", str(src), "-o", str(binary)],
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(0, result.returncode, result.stderr)
            subprocess.run([str(binary)], check=True, timeout=10)

    def test_production_ribbon_warning_surfaces_and_contrast(self):
        import xml.etree.ElementTree as ET
        runtime = shutil.which("java")
        if not runtime:
            self.skipTest("Java unavailable")
        source = controls.read("android/app/src/main/java/app/organicmaps/incar/InCarDrivingUi.java")
        render = controls.method_body(source, "private static void renderRibbon(").replace("Color.TRANSPARENT", "0")
        contrast = controls.read("android/app/src/main/java/app/organicmaps/incar/InCarContrast.java")
        contrast = re.sub(r"^(?:package|import) .*;\n", "", contrast, flags=re.M).replace("Color.", "android.graphics.Color.")
        self.assertIn("renderRibbon(activity, snapshot.navigating && warning,", source)
        colours = {}
        for path in ("android/app/src/main/res/values/in_car_shared_fallbacks.xml",
                     "android/app/src/inCar/res/values/colors.xml",
                     "android/app/src/inCar/res/values/in_car_navigation_colours.xml"):
            colours.update({x.get("name"): x.text for x in ET.parse(ROOT / path).getroot() if x.tag == "color"})
        palettes = []
        for night in (False, True):
            values = dict(colours)
            if night:
                for path in ("values-night/colors.xml", "values-night/in_car_navigation_colours.xml"):
                    values.update({x.get("name"): x.text for x in ET.parse(
                        ROOT / "android/app/src/inCar/res" / path).getroot() if x.tag == "color"})
            def resolve(token):
                value = values[token].strip()
                return resolve(value[7:]) if value.startswith("@color/") else value
            names = sorted(set(re.findall(r"R\.color\.(\w+)", render)))
            palettes.append("new int[]{" + ",".join("(int)0x" + resolve(n).removeprefix("#") for n in names) + "}")
        ids = sorted(set(re.findall(r"R\.id\.(\w+)", render)) | {"in_car_nav_speed", "nav_speed_limit"})
        resources = "class R { static class id {" + "".join(
            f"static final int {n}={i};" for i, n in enumerate(ids)) + "} static class color {" + "".join(
            f"static final int {n}={i};" for i, n in enumerate(names)) + "}}"
        harness = r'''
import java.util.*;
class View {
 static final int VISIBLE=0,INVISIBLE=4;
 int background=0x12345678,visibility=VISIBLE;
 Map<Integer,View> children=new HashMap<>();
 @SuppressWarnings("unchecked") <T extends View> T findViewById(int id){return (T)children.get(id);}
 void setBackgroundColor(int c){background=c;}
 void setVisibility(int v){visibility=v;}
 int getVisibility(){return visibility;}
}
class TextView extends View { int color; void setTextColor(int c){color=c;} }
class ImageView extends View { int tint; }
class LanesView extends View { int active,inactive,highlight; void setLaneColors(int a,int b,int c){active=a;inactive=b;highlight=c;} }
class MwmActivity extends View { int[] colors; }
class ColorStateList { int color; static ColorStateList valueOf(int c){var r=new ColorStateList();r.color=c;return r;} }
class ImageViewCompat { static void setImageTintList(ImageView v,ColorStateList c){v.tint=c.color;} }
class ContextCompat { static int getColor(MwmActivity a,int id){return a.colors[id];} }
class InCarSpeedDisplayPolicy {
 enum Severity { WARNING,SEVERE }
 static Severity current=Severity.SEVERE;
 static Severity severity(){return current;}
}
class ColorUtils {
 static int blendARGB(int a,int b,float f){
  int c=0; for(int shift:new int[]{0,8,16,24})c|=((int)(((a>>>shift)&255)*(1-f)+((b>>>shift)&255)*f))<<shift;
  return c;
 }
 static double channel(int n){double v=n/255.0;return v<=0.04045?v/12.92:Math.pow((v+0.055)/1.055,2.4);}
 static double luminance(int c){return .2126*channel((c>>>16)&255)+.7152*channel((c>>>8)&255)+.0722*channel(c&255);}
 static int setAlphaComponent(int c,int a){return (c&0xffffff)|(a<<24);}
 static int compositeColors(int f,int b){
  if((b>>>24)!=255)throw new AssertionError("test requires opaque backing");
  int a=f>>>24,c=0xff000000;
  for(int shift:new int[]{0,8,16})c|=((((f>>>shift)&255)*a+((b>>>shift)&255)*(255-a))/255)<<shift;
  return c;
 }
 static double calculateContrast(int a,int b){if((b>>>24)!=255)throw new IllegalArgumentException("translucent background");double x=luminance(a)+.05,y=luminance(b)+.05;return Math.max(x,y)/Math.min(x,y);}
}
''' + resources + contrast + r'''
class RibbonTest {
 static void renderRibbon(MwmActivity activity,boolean warning,float strength){''' + render + r'''}
 static void check(boolean ok){if(!ok)throw new AssertionError();}
 public static void main(String[] args){
  int[][] palettes={''' + ",".join(palettes) + r'''};
  for(int[] palette:palettes)for(boolean landscape:new boolean[]{false,true})for(boolean hasLanes:new boolean[]{false,true}){
   MwmActivity a=new MwmActivity(); a.colors=palette;
   for(int id=0;id<''' + str(len(ids)) + r''';id++)a.children.put(id,new View());
   for(int id:new int[]{R.id.nav_next_turn_frame,R.id.nav_next_next_turn_frame}){
    a.children.get(id).children.put(R.id.turn,new ImageView());
    a.children.get(id).children.put(R.id.distance,new TextView());
   }
   a.children.get(R.id.street_frame).children.put(R.id.street,new TextView());
   a.children.put(R.id.in_car_nav_guidance_label,new TextView());
   LanesView lanes=new LanesView(); lanes.visibility=hasLanes?View.VISIBLE:View.INVISIBLE;
   a.children.put(R.id.lanes,lanes);
   if(!landscape){a.children.remove(R.id.in_car_nav_guidance_group);a.children.remove(R.id.in_car_nav_immediate_group);}
   // Fractional live speed ratios can truncate two opaque alpha channels to FE.
   // Include the actual 44–50% warning range in addition to the endpoint checks.
   List<Float> strengths=new ArrayList<>(Arrays.asList(0f,.18f,.5f,.8f,1f));
   for(int i=0;i<=500;i++)strengths.add((float)(.44+.06*i/500));
   boolean sawTranslucent=false;
   for(var severity:InCarSpeedDisplayPolicy.Severity.values())for(float strength:strengths){
    InCarSpeedDisplayPolicy.current=severity;
    renderRibbon(a,false,0);
    int original=a.children.get(R.id.nav_next_next_turn_frame).background;
    renderRibbon(a,strength>0,strength);
    View after=a.children.get(R.id.nav_next_next_turn_frame),now=a.children.get(R.id.nav_next_turn_frame);
    check((after.background!=original)==(strength>0));
    check(lanes.background==after.background && after.background==now.background);
    TextView label=a.findViewById(R.id.in_car_nav_guidance_label);
    TextView distance=now.findViewById(R.id.distance);
    check(ColorUtils.calculateContrast(label.color,ColorUtils.compositeColors(after.background,a.colors[R.color.bg_cards]|0xff000000))>=4.5);
    check(ColorUtils.calculateContrast(distance.color,ColorUtils.compositeColors(now.background,a.colors[R.color.bg_cards]|0xff000000))>=4.5);
    int visibleSurface=ColorUtils.compositeColors(lanes.background,a.colors[R.color.bg_cards]|0xff000000);
    if((lanes.background>>>24)<255)sawTranslucent=true;
    check(ColorUtils.calculateContrast(lanes.active,lanes.highlight==0?visibleSurface:lanes.highlight)>=4.5);
    check(ColorUtils.calculateContrast(lanes.inactive,visibleSurface)>=3.0);
    check(lanes.highlight!=0||ColorUtils.calculateContrast(lanes.active,lanes.inactive)>=1.5);
    check(a.children.get(R.id.in_car_nav_speed).background==0x12345678);
    check(a.children.get(R.id.nav_speed_limit).background==0x12345678);
    renderRibbon(a,false,0);
    check(after.background==original);
   }
   check(sawTranslucent);
  }
 }
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "RibbonTest.java"
            src.write_text(harness)
            color = Path(tmp) / "android/graphics/Color.java"
            color.parent.mkdir(parents=True)
            color.write_text("package android.graphics; public class Color { public static final int BLACK=0xff000000,WHITE=0xffffffff; }")
            compiler = Path(tmp) / "Compile.java"
            compiler.write_text("class Compile { public static void main(String[] a) { "
                                "System.exit(javax.tools.ToolProvider.getSystemJavaCompiler().run(null, null, null, a)); }}")
            result = subprocess.run([runtime, str(compiler), "-d", tmp, str(src), str(color)],
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(0, result.returncode, result.stderr)
            subprocess.run([runtime, "-cp", tmp, "RibbonTest"], check=True, timeout=10)

    def test_production_location_hold_keeps_metadata_and_rejects_older_fixes(self):
        compiler = shutil.which("c++") or shutil.which("g++")
        if not compiler:
            self.skipTest("C++ compiler unavailable")
        body = controls.method_body(controls.read("libs/drape_frontend/my_position_controller.cpp"),
                                    "void MyPositionController::OnLocationUpdate(")
        # Execute the production acceptance/hold prefix, before unrelated animation/rendering.
        prefix = body[:body.index("  bool const isMovingFast")]
        production = controls.read("libs/drape_frontend/my_position_controller.cpp")
        lose = controls.method_body(production, "void MyPositionController::LoseLocation(")
        visible = controls.method_body(production, "bool MyPositionController::IsModeHasPosition(")
        stale = re.search(r"double const kMaxUpdateLocationInvervalSec = [^;]+;", production).group(0)
        source = r'''
#include "drape_frontend/my_position_driving_policy.hpp"
#include <cmath>
#include <cassert>
namespace replay { namespace driving_policy = df::driving_policy;
struct Point { double x=0,y=0; };
struct Rect { double SizeX() const { return 20; } };
namespace m2 { using PointD=Point; using RectD=Rect; }
namespace mercator {
Point FromLatLon(double x,double y) { return {x,y}; }
double DistanceOnEarth(Point a,Point b) { return std::abs(a.x-b.x); }
Rect MetersToXY(double,double,double) { return {}; }
}
namespace location {
enum Mode { PendingPosition, NotFollowNoPosition, Follow, FollowAndRotate, NotFollow };
struct GpsInfo {
 double m_monotonicTimestamp=20,m_timestamp=20,m_latitude=42,m_longitude=0;
 double m_horizontalAccuracy=5,m_speed=1;
 bool HasMonotonicTimestamp() const { return m_monotonicTimestamp>0; }
 bool HasSpeed() const { return true; }
}; }

constexpr double kUnknownAutoZoom=-1;
''' + stale + r'''
struct Owner {
 bool m_isInRouting=false,m_isDrivingView=true,m_isPositionAssigned=true;
 bool m_positionIsObsolete=false;
 location::Mode m_mode=location::FollowAndRotate;
 void ChangeMode(location::Mode m){m_mode=m;}
 Point Position(){return m_position;}
 struct Listener {void PositionChanged(Point,bool){}} *m_listener=nullptr;
 void LoseLocation(){''' + lose + r'''}
 bool IsModeHasPosition()const{''' + visible + r'''}
 bool m_hasLastHeldDrivingPosition=false;
 int64_t m_lastRecenterObservationNanos=19000000000;
 Point m_position{41,0},m_lastHeldDrivingPosition;
 double m_errorRadius=0,m_horizontalAccuracy=100,m_autoScale2d=0,m_autoScale3d=0;
 double CalculateZoomBySpeed(double,bool) { return 2; }
 Point GetDrawablePosition() { return m_position; }
 double GetDrawableAzimut() { return 0; }
 void RefreshLocationFreshness(location::GpsInfo const & info) {
   m_lastRecenterObservationNanos=static_cast<int64_t>(info.m_monotonicTimestamp*1e9);
 }
 void update(location::GpsInfo const & info) {
''' + prefix + r'''
 }
};
}
int main() {
 using namespace replay;
 Owner o; replay::location::GpsInfo fix;
 o.update(fix);
 assert(o.m_position.x==41 && o.m_lastHeldDrivingPosition.x==42 && o.m_hasLastHeldDrivingPosition);
 assert(o.m_horizontalAccuracy==5 && o.m_errorRadius==10 && o.m_autoScale2d==4);
 fix.m_monotonicTimestamp=19; fix.m_latitude=99; fix.m_horizontalAccuracy=70;
 o.update(fix);
 assert(o.m_lastHeldDrivingPosition.x==42 && o.m_horizontalAccuracy==5 && o.m_hasLastHeldDrivingPosition);
 assert(o.m_lastRecenterObservationNanos==20000000000);
 // One metre per second in a queue. The rendered position must follow cumulative progress.
 fix.m_horizontalAccuracy=2;
 for(int i=1;i<=18;++i) {
   fix.m_monotonicTimestamp=20+i; fix.m_latitude=42+i;
   o.update(fix);
   assert(fix.m_latitude-o.m_position.x<=3);
 }
 const double atStop=o.m_position.x;
 fix.m_speed=0; fix.m_monotonicTimestamp=39; fix.m_latitude=atStop+1.5;
 o.update(fix);
 assert(o.m_position.x==atStop && o.m_hasLastHeldDrivingPosition);
 // A final precise fix must still catch up even if the provider now reports zero speed.
 fix.m_latitude=atStop+9; fix.m_monotonicTimestamp=40;
 o.update(fix);
 assert(o.m_position.x==atStop+9 && !o.m_hasLastHeldDrivingPosition);
 for(auto mode : {replay::location::FollowAndRotate,replay::location::NotFollow}) {
   Owner lost;lost.m_mode=mode;lost.LoseLocation();
   assert(!lost.IsModeHasPosition());
   fix.m_latitude=42;fix.m_speed=0;fix.m_horizontalAccuracy=2;
   lost.update(fix);
   // The normal acceptance path must run so the mode and listener can recover.
   assert(lost.m_position.x==42 && !lost.m_hasLastHeldDrivingPosition);
 }
 Owner obsolete;obsolete.m_positionIsObsolete=true;
 obsolete.update(fix);
 assert(obsolete.m_position.x==42 && !obsolete.m_hasLastHeldDrivingPosition);
 Owner suspended;fix.m_monotonicTimestamp=55;suspended.update(fix);
 assert(suspended.m_position.x==42 && !suspended.m_hasLastHeldDrivingPosition);
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "held.cpp"
            binary = Path(tmp) / "held"
            src.write_text(source)
            subprocess.run([compiler, "-D__ANDROID__", "-std=c++20", "-DRELEASE", "-ffast-math",
                            "-I", str(ROOT / "libs"), str(src), "-o", str(binary)],
                           check=True, timeout=30)
            subprocess.run([str(binary)], check=True, timeout=10)

    def test_one_outstanding_location_timeout_uses_the_latest_fix(self):
        compiler = shutil.which("c++") or shutil.which("g++")
        if not compiler:
            self.skipTest("C++ compiler unavailable")
        production = controls.read("libs/drape_frontend/my_position_controller.cpp")
        refresh = controls.method_body(production, "void MyPositionController::RefreshLocationFreshness(")
        check = controls.method_body(production, "void MyPositionController::CheckUpdateLocation(")
        macro = production[production.index("#define CHECK_ON_TIMEOUT"):production.index(
            "void MyPositionController::CheckNotFollowRouting(")]
        source = r'''
#include <chrono>
#include <functional>
#include <cmath>
#include <cstdint>
#include <cassert>
double now = 1.0;
struct Timer {
 double last=0;
 void Reset(){last=now;}
 double ElapsedSeconds() const {return now-last;}
};
struct ThreadsCommutator {enum ThreadName {RenderThread};};
struct DrapeNotifier {
 static constexpr uint64_t kInvalidId=0;
 uint64_t count=0;
 double deadline=0;
 std::function<void(uint64_t)> callback;
 uint64_t Notify(ThreadsCommutator::ThreadName, std::chrono::steady_clock::duration d, bool repeating,
                 std::function<void(uint64_t)> cb) {
   assert(!repeating);callback=cb;deadline=now+std::chrono::duration<double>(d).count();return ++count;
 }
};
constexpr double kMaxUpdateLocationInvervalSec=30.0,kUnknownAutoZoom=-1;
void ResetNotification(uint64_t &n){n=0;}
struct Info {double m_timestamp;};
int64_t PositionClockNanos(){return 0;}
''' + macro + r'''
struct Owner {
 DrapeNotifier notifier;
 DrapeNotifier *m_notifier=&notifier;
 uint64_t m_updateLocationNotifyId=0;
 Timer m_updateLocationTimer;
 bool m_positionIsObsolete=false;
 double m_lastLocationTimestamp=0,m_autoScale2d=1,m_autoScale3d=1;
 int64_t m_lastRecenterObservationNanos=0,m_recenterDeadlineNanos=0;
 void TryRecenterPosition(int64_t){}
 bool IsModeHasPosition() const {return true;}
 void refresh(Info const &info){''' + refresh + r'''}
 void CheckUpdateLocation(){''' + check + r'''}
};
int main(){
 Owner o;
 auto &n=o.notifier;
 for(int i=0;i<290;++i){
   now=1.0+i/10.0;
   o.refresh({now});
   o.CheckUpdateLocation();
 }
 assert(n.count==1 && n.deadline==31.0);
 auto first=n.callback;
 now=31;first(1);
 assert(!o.m_positionIsObsolete && n.count==2 && std::abs(n.deadline-59.9)<0.002);
 first(1);
 assert(n.count==2 && o.m_updateLocationNotifyId==2);
 now=n.deadline;auto second=n.callback;second(2);
 assert(o.m_positionIsObsolete && o.m_autoScale2d==-1 && n.count==2);
 now=80;o.refresh({now});o.CheckUpdateLocation();
 assert(!o.m_positionIsObsolete && n.count==3);
 // A render beats the callback to expiry. A new fix arrives before the old callback.
 now=111;o.CheckUpdateLocation();assert(o.m_positionIsObsolete);
 now=112;o.refresh({now});o.CheckUpdateLocation();
 auto late=n.callback;late(3);
 assert(!o.m_positionIsObsolete && n.count==4 && n.deadline==142);
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "timeout.cpp"
            exe = src.with_suffix("")
            src.write_text(source)
            subprocess.run([compiler, "-std=c++20", str(src), "-o", str(exe)], check=True, timeout=30)
            subprocess.run([str(exe)], check=True, timeout=10)

    def test_accessibility_interaction_cancels_without_swallowing_events(self):
        runtime = shutil.which("java")
        if not runtime:
            self.skipTest("Java unavailable: accessibility cancellation NOT_RUN")
        activity = controls.read("android/app/src/main/java/app/organicmaps/MwmActivity.java")
        create = controls.method_body(activity, "protected void onSafeCreate(")
        self.assertLess(create.index("setContentView("), create.index("installInCarAccessibilityCancellation();"))
        install = controls.method_body(activity, "private void installInCarAccessibilityCancellation()")
        cancel = controls.method_body(activity, "public void cancelInCarNavigationCountdown()")
        files = {
            "android/os/Build.java": "package android.os; public class Build { public static class VERSION { public static int SDK_INT=29; } public static class VERSION_CODES { public static final int Q=29; } }",
            "android/view/View.java": r'''package android.view;
public class View { public static class AccessibilityDelegate {
 public boolean allow=true; public int calls,forwarded; public final android.view.accessibility.AccessibilityNodeProvider provider=new android.view.accessibility.AccessibilityNodeProvider();
 public boolean onRequestSendAccessibilityEvent(ViewGroup host,View child,android.view.accessibility.AccessibilityEvent e){++calls;return allow;}
 public void sendAccessibilityEvent(View v,int t){forwarded|=1;}
 public void sendAccessibilityEventUnchecked(View v,android.view.accessibility.AccessibilityEvent e){forwarded|=2;}
 public boolean dispatchPopulateAccessibilityEvent(View v,android.view.accessibility.AccessibilityEvent e){forwarded|=4;return allow;}
 public void onPopulateAccessibilityEvent(View v,android.view.accessibility.AccessibilityEvent e){forwarded|=8;}
 public void onInitializeAccessibilityEvent(View v,android.view.accessibility.AccessibilityEvent e){forwarded|=16;}
 public void onInitializeAccessibilityNodeInfo(View v,android.view.accessibility.AccessibilityNodeInfo i){forwarded|=32;}
 public android.view.accessibility.AccessibilityNodeProvider getAccessibilityNodeProvider(View v){forwarded|=64;return provider;}
 public boolean performAccessibilityAction(View v,int a,android.os.Bundle b){forwarded|=128;return allow;}
 public void addExtraDataToAccessibilityNodeInfo(View v,android.view.accessibility.AccessibilityNodeInfo i,String key,android.os.Bundle b){forwarded|=256;}
} }''',
            "android/view/ViewGroup.java": "package android.view; public class ViewGroup extends View { public AccessibilityDelegate delegate; public int getterCalls; public AccessibilityDelegate getAccessibilityDelegate(){++getterCalls;return delegate;} public void setAccessibilityDelegate(AccessibilityDelegate d){delegate=d;} }",
            "android/os/Bundle.java": "package android.os; public class Bundle {}",
            "android/view/accessibility/AccessibilityNodeInfo.java": "package android.view.accessibility; public class AccessibilityNodeInfo {}",
            "android/view/accessibility/AccessibilityNodeProvider.java": "package android.view.accessibility; public class AccessibilityNodeProvider {}",
            "androidx/annotation/NonNull.java": "package androidx.annotation; public @interface NonNull {}",
            "androidx/annotation/Nullable.java": "package androidx.annotation; public @interface Nullable {}",
            "android/view/accessibility/AccessibilityEvent.java": r'''package android.view.accessibility;
public class AccessibilityEvent {
 public static final int TYPE_VIEW_ACCESSIBILITY_FOCUSED=32768,TYPE_VIEW_ACCESSIBILITY_FOCUS_CLEARED=65536,
 TYPE_VIEW_SCROLLED=4096,TYPE_WINDOW_CONTENT_CHANGED=2048,TYPE_VIEW_CLICKED=1,TYPE_VIEW_LONG_CLICKED=2;
 private final int type; public AccessibilityEvent(int t){type=t;} public int getEventType(){return type;}
}''',
            "AccessibilityTest.java": r'''import android.view.*;
import android.view.accessibility.AccessibilityEvent;
import app.organicmaps.incar.InCarNavigationCountdownPolicy;
@interface NonNull {}
class BuildConfig {static boolean IS_IN_CAR=true;}
class Countdown {final InCarNavigationCountdownPolicy policy=new InCarNavigationCountdownPolicy();boolean pending=true;
 boolean hasPendingAction(){return pending;}void cancel(){pending=false;policy.cancel();}}
class Window {ViewGroup root=new ViewGroup();View getDecorView(){return root;}}
class Host {
 Window window=new Window();Countdown mInCarNavigationCountdown=new Countdown();long mInCarInteractionGeneration;boolean destroyed;
 boolean isDestroyed(){return destroyed;}
 Window getWindow(){return window;}
 void install(){''' + install + r'''}
 void cancelInCarNavigationCountdown(){''' + cancel + r'''}
}
public class AccessibilityTest {
 static void check(boolean b){if(!b)throw new AssertionError();}
 public static void main(String[] args){
  for(boolean inCar:new boolean[]{true,false})for(int sdk:new int[]{21,29})for(boolean existing:new boolean[]{true,false}){
   for(boolean destroyed:new boolean[]{true,false})for(int type:new int[]{32768,65536,4096,2048,1,2}){
    BuildConfig.IS_IN_CAR=inCar;android.os.Build.VERSION.SDK_INT=sdk;
    Host h=new Host();h.destroyed=destroyed;View.AccessibilityDelegate original=new View.AccessibilityDelegate();original.allow=false;
    if(existing)h.window.root.delegate=original;
    h.install();boolean hooked=inCar&&sdk>=29;check(h.window.root.getterCalls==(hooked?1:0));
    h.mInCarNavigationCountdown.policy.arm("START",1,2,0);
    boolean allowed=h.window.root.delegate==null||h.window.root.delegate.onRequestSendAccessibilityEvent(h.window.root,new View(),new AccessibilityEvent(type));
    boolean cancelled=hooked&&!destroyed&&type!=2048;
    check(h.mInCarNavigationCountdown.policy.dispatch(2000,true)==!cancelled);
    check(h.mInCarInteractionGeneration==(cancelled?1:0));
    if(existing){
     check(!allowed&&original.calls==1); // Delegate forwarding/return value is unchanged.
     View.AccessibilityDelegate d=h.window.root.delegate;View v=new View();AccessibilityEvent e=new AccessibilityEvent(2048);
     d.sendAccessibilityEvent(v,1);d.sendAccessibilityEventUnchecked(v,e);check(!d.dispatchPopulateAccessibilityEvent(v,e));
     d.onPopulateAccessibilityEvent(v,e);d.onInitializeAccessibilityEvent(v,e);
     d.onInitializeAccessibilityNodeInfo(v,new android.view.accessibility.AccessibilityNodeInfo());
     check(d.getAccessibilityNodeProvider(v)==original.provider);
     check(!d.performAccessibilityAction(v,0,new android.os.Bundle()));
     d.addExtraDataToAccessibilityNodeInfo(v,new android.view.accessibility.AccessibilityNodeInfo(),"extra",new android.os.Bundle());
     check(original.forwarded==511);
    }
    if(cancelled)check(!h.mInCarNavigationCountdown.policy.arm("START",1,2,3000));
   }
  }
  BuildConfig.IS_IN_CAR=true;android.os.Build.VERSION.SDK_INT=29;
  Host h=new Host();h.install();h.mInCarNavigationCountdown.policy.arm("GO_TO",1,2,0);
  h.cancelInCarNavigationCountdown();long interaction=h.mInCarInteractionGeneration;
  h.window.root.delegate.onRequestSendAccessibilityEvent(h.window.root,new View(),new AccessibilityEvent(1));
  check(h.mInCarInteractionGeneration==interaction); // Owned click already cancelled; queued START may arm.
  check(h.mInCarNavigationCountdown.policy.arm("START",1,2,0));
  check(h.mInCarNavigationCountdown.policy.dispatch(2000,true));
 }
}'''
        }
        files["app/organicmaps/incar/InCarNavigationCountdownPolicy.java"] = controls.read(
            "android/app/src/main/java/app/organicmaps/incar/InCarNavigationCountdownPolicy.java")
        files["app/organicmaps/incar/InCarAccessibilityDelegate.java"] = controls.read(
            "android/app/src/main/java/app/organicmaps/incar/InCarAccessibilityDelegate.java")
        with tempfile.TemporaryDirectory() as tmp:
            sources = []
            for path, content in files.items():
                target = Path(tmp) / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content)
                sources.append(str(target))
            compiler = Path(tmp) / "Compile.java"
            compiler.write_text("class Compile { public static void main(String[] a) { "
                                "System.exit(javax.tools.ToolProvider.getSystemJavaCompiler().run(null, null, null, a)); }}")
            subprocess.run([runtime, str(compiler), "-d", tmp, *sources], check=True, timeout=30)
            subprocess.run([runtime, "-cp", tmp, "AccessibilityTest"], check=True, timeout=10)

    def test_incar_map_overlays_share_day_night_palette_and_warning_tint(self):
        import xml.etree.ElementTree as ET
        base = ROOT / "android/app/src/inCar/res"
        def colours(path):
            return {x.get("name"): (x.text or "").strip()
                    for x in ET.parse(base / path).getroot() if x.tag == "color"}
        day = colours("values/colors.xml")
        night = colours("values-night/colors.xml")
        for token in ("in_car_camera_rail_surface", "in_car_quick_foreground",
                      "in_car_map_control_outline", "in_car_surface_overlay",
                      "in_car_selection_accent"):
            self.assertIn(token, day)
            self.assertIn(token, night)
            if token == "in_car_quick_foreground":
                self.assertEqual("#FF000000", day[token])
                self.assertEqual(day[token], night[token])
            else:
                self.assertNotEqual(day[token], night[token])
        camera = controls.read("android/app/src/inCar/res/drawable/in_car_camera_rail.xml")
        quick = controls.read("android/app/src/inCar/res/drawable/in_car_quick_rail.xml")
        self.assertIn("@color/in_car_camera_rail_surface", camera)
        self.assertIn("@color/in_car_quick_surface", quick)
        for rail in (camera, quick):
            self.assertIn("@color/in_car_map_control_outline", rail)
        overlay = controls.read("android/app/src/main/java/app/organicmaps/incar/InCarDrivingUi.java")
        self.assertIn("group.setBackgroundColor(immediateBackground)", overlay)
        self.assertIn("immediateGroup.setBackgroundColor(immediateBackground)", overlay)
        theme = controls.read("android/app/src/main/java/app/organicmaps/util/ThemeSwitcher.java")
        self.assertIn("ThemeUtils.isDarkTheme(context)", theme)
        self.assertIn("calculateMapStyle(isDarkMode)", theme)

    def test_map_dock_two_column_geometry_and_transparent_camera_cells(self):
        import xml.etree.ElementTree as ET
        base = ROOT / "android/app/src"
        ns = "{http://schemas.android.com/apk/res/android}"
        values = ET.parse(base / "main/res/values/in_car_runtime_ui.xml").getroot()
        dims = {node.get("name"): (node.text or "").strip() for node in values if node.tag == "dimen"}
        self.assertEqual("69dp", dims["in_car_map_rail_cell_size"])
        self.assertEqual("8dp", dims["in_car_map_dock_edge"])
        self.assertEqual("12dp", dims["in_car_map_dock_column_gap"])
        self.assertEqual("8dp", dims["in_car_map_dock_footer_gap"])
        self.assertEqual("77dp", dims["in_car_map_dock_browse_reserve"])
        for layout in ("layout", "layout-land"):
            path = base / f"inCar/res/{layout}/map_buttons_bottom.xml"
            footer = ET.parse(path).getroot()
            dock = next(x for x in footer if x.get(ns+"id") == "@+id/in_car_browsing_controls")
            self.assertEqual("LinearLayout", dock.tag)
            self.assertEqual("@dimen/in_car_map_dock_edge", dock.get(ns+"paddingBottom"))
            search = next(x for x in dock if x.get("layout") == "@layout/map_buttons_search_square")
            menu = next(x for x in dock if x.get("layout") == "@layout/map_buttons_menu")
            self.assertEqual("wrap_content", search.get(ns+"layout_width"))
            self.assertEqual("wrap_content", menu.get(ns+"layout_width"))
            self.assertEqual("@dimen/in_car_map_dock_column_gap", search.get(ns+"layout_marginEnd"))
            self.assertIsNone(menu.get(ns+"layout_marginEnd"))
        camera = ET.parse(base / "inCar/res/layout/map_buttons_zoom.xml").getroot()
        rail = next(x for x in camera if x.get(ns+"id") == "@+id/zoom_buttons_container")
        for child in rail:
            if child.get(ns+"id") in ("@+id/nav_zoom_in", "@+id/nav_zoom_out",
                                      "@+id/in_car_camera_view_recenter"):
                self.assertEqual("androidx.appcompat.widget.AppCompatImageButton", child.tag)
                self.assertEqual("@drawable/in_car_map_rail_cell_feedback", child.get(ns+"background"))
        policy = controls.read("android/app/src/main/java/app/organicmaps/incar/InCarMapDockPolicy.java")
        quick = controls.read("android/app/src/main/java/app/organicmaps/incar/InCarQuickDestinationsUi.java")
        controller = controls.read("android/app/src/main/java/app/organicmaps/maplayer/MapButtonsController.java")
        self.assertIn("quickBottomMarginPx", policy)
        self.assertIn("quickPhysicalOffsetPx", quick)
        self.assertIn("positionCameraFrame", controller)
        self.assertIn("InCarQuickDestinationsUi.refreshDockGeometry(activity)", controller)
        self.assertIn("public static void refreshDockGeometry(", quick)
        self.assertNotIn("cameraColumn = horizontalCamera", quick)
        self.assertNotIn("mBottomButtonsHeight + mSystemBottomInset", quick)
        visuals = controls.read("android/app/src/main/java/app/organicmaps/util/InCarVisuals.java")
        self.assertIn("footer.setLayoutDirection(left ? View.LAYOUT_DIRECTION_LTR : View.LAYOUT_DIRECTION_RTL)", visuals)
        # Compile and run the actual production pure geometry methods rather
        # than merely comparing numbers manufactured by this Python test.
        java = shutil.which("java")
        if java:
            methods = []
            for method in ("cameraBottomFor", "quickBottomFor", "quickPhysicalOffsetFor"):
                match = re.search(r"  static int " + method + r"\([^)]*\)\s*\{", policy)
                self.assertIsNotNone(match, method)
                opening = policy.index("{", match.start())
                depth, end = 1, opening + 1
                while depth:
                    depth += (policy[end] == "{") - (policy[end] == "}")
                    end += 1
                methods.append(policy[match.start():end])
            harness = ("class DockGeometryTest {\n" + "\n".join(methods) +
                       """\npublic static void main(String[] ignored) {
  for (int size : new int[] {55, 69}) {
    int edge=8, gap=12, footerGap=8, width=1280;
    assert quickPhysicalOffsetFor(edge,size,gap,false)==edge+size+gap;
    assert quickPhysicalOffsetFor(edge,size,gap,true)==edge;
    assert cameraBottomFor(size,footerGap)==size+footerGap;
    assert quickBottomFor(size,footerGap,edge,0)==size+footerGap+edge;
    assert quickBottomFor(size,footerGap,edge,size)==size+2*footerGap+edge+size;
    int rightCamera=width-edge-size;
    int leftQuick=rightCamera-size-gap;
    assert leftQuick>=0 && leftQuick+size+gap==rightCamera;
  }
}
}""")
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "DockGeometryTest.java"
                path.write_text(harness)
                subprocess.run([java, "-ea", str(path)], check=True, timeout=30)
        driving = controls.read("android/app/src/main/java/app/organicmaps/incar/InCarDrivingUi.java")
        self.assertIn("final View zoomIn = scope.findViewById(R.id.nav_zoom_in)", driving)
        self.assertIn("final FloatingActionButton drivingView = scope.findViewById", driving)
        ids = {child.get(ns+"id") for child in rail if child.get(ns+"id")}
        self.assertEqual({"@+id/nav_zoom_in", "@+id/nav_zoom_out",
                          "@+id/in_car_camera_view_recenter"}, ids)
        follow = ET.parse(base / "inCar/res/layout/map_buttons_myposition.xml").getroot()
        self.assertEqual("androidx.appcompat.widget.AppCompatImageButton", follow.tag)
        self.assertEqual("@drawable/in_car_map_rail_cell_feedback", follow.get(ns+"background"))
        self.assertEqual("fitCenter", follow.get(ns+"scaleType"))


    def test_incar_quick_icon_contrast_on_extreme_map_tiles(self):
        """Verify black glyph contrast is independent of the map underneath."""
        day = controls.read("android/app/src/inCar/res/values/colors.xml")
        night = controls.read("android/app/src/inCar/res/values-night/colors.xml")
        rail = ET.fromstring(controls.read("android/app/src/inCar/res/drawable/in_car_quick_rail.xml"))
        ns = "{http://schemas.android.com/apk/res/android}"
        self.assertEqual("@color/in_car_quick_surface", rail.find("solid").get(ns + "color"))

        def resolve(source, name):
            resources = {node.get("name"): (node.text or "").strip()
                         for node in ET.fromstring(source).findall("color")}
            visited = set()
            while name not in visited:
                visited.add(name)
                value = resources[name]
                if not value.startswith("@color/"):
                    self.assertRegex(value, r"^#[0-9A-Fa-f]{8}$")
                    return tuple(bytes.fromhex(value[1:]))
                name = value.split("/", 1)[1]
            self.fail("circular colour alias")

        def linear(v):
            c = v / 255.0
            return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

        def lum(rgb):
            return sum(w * linear(c) for w, c in zip((0.2126, 0.7152, 0.0722), rgb))

        def ratio(a, b):
            hi, lo = sorted((lum(a), lum(b)), reverse=True)
            return (hi + 0.05) / (lo + 0.05)

        for source in (day, night):
            _, *ink = resolve(source, "in_car_quick_foreground")
            alpha, *surface = resolve(source, "in_car_quick_surface")
            self.assertEqual(alpha, 230)
            self.assertEqual(ink, [0, 0, 0])
            for tile in (0, 255):
                composited = tuple(round((alpha * x + (255 - alpha) * tile) / 255)
                                   for x in surface)
                self.assertGreaterEqual(ratio(ink, composited), 7.0, (ink, tile))

    def test_incar_start_build_progress_keeps_label_on_disabled_surface(self):
        progress = controls.read("android/app/src/main/java/app/organicmaps/widget/RoutingProgressButton.kt")
        self.assertIn("if (BuildConfig.IS_IN_CAR) height - resources.getDimension(R.dimen.nav_progress) else 0f",
                      progress)
        self.assertIn("drawRect(width - fillWidth, top", progress)
        self.assertIn("drawRect(0f, top, fillWidth", progress)

    def test_start_rail_uses_padded_width_and_physical_anchor(self):
        java = shutil.which("java")
        if not java:
            self.skipTest("Java unavailable: START rail geometry NOT_RUN")
        source = controls.read("android/app/src/main/java/app/organicmaps/routing/RoutingPlanFragment.java")
        method = controls.method_body(source, "private void updateInCarStartRailWidth()")
        harness = r"""class RailGeometryTest {
static class BuildConfig { static boolean IS_IN_CAR=true; }
static class Gravity { static int BOTTOM=80, RIGHT=5; }
static class ViewGroup { static class LayoutParams {} }
static class androidx { static class coordinatorlayout { static class widget {
 static class CoordinatorLayout { static class LayoutParams extends ViewGroup.LayoutParams {
  int width, rightMargin, gravity, anchorGravity;
 } }
} } }
static class R { static class dimen { static int margin_base=1, nav_menu_landscape_width=2; } }
static class Resources { int getDimensionPixelSize(int id) { return id==1 ? 16 : 440; } }
static class View {
 int width=300, left=20, right=40, updates;
 androidx.coordinatorlayout.widget.CoordinatorLayout.LayoutParams params=
  new androidx.coordinatorlayout.widget.CoordinatorLayout.LayoutParams();
 int getWidth(){return width;} int getPaddingLeft(){return left;} int getPaddingRight(){return right;}
 ViewGroup.LayoutParams getLayoutParams(){return params;}
 void setLayoutParams(ViewGroup.LayoutParams p){updates++;}
}
View mButtonsLayout=new View(), mRoutingBottomContainer=new View();
Resources getResources(){return new Resources();}
void update(){""" + method + r"""}
public static void main(String[] args) {
 RailGeometryTest r=new RailGeometryTest();
 r.update();
 assert r.mButtonsLayout.params.width==208;
 assert r.mButtonsLayout.params.rightMargin==16;
 assert r.mButtonsLayout.params.gravity==85 && r.mButtonsLayout.params.anchorGravity==85;
 int updates=r.mButtonsLayout.updates; r.update(); assert r.mButtonsLayout.updates==updates;
 r.mButtonsLayout.params.anchorGravity=80; r.update(); assert r.mButtonsLayout.params.anchorGravity==85;
 r.mRoutingBottomContainer.width=800; r.update(); assert r.mButtonsLayout.params.width==440;
 r.mRoutingBottomContainer.width=70; r.update(); assert r.mButtonsLayout.params.width==0;
}
}"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "RailGeometryTest.java"
            path.write_text(harness)
            subprocess.run([java, "-ea", str(path)], check=True, timeout=30)

    def test_incar_default_speed_pair_and_compass_clearance(self):
        layout = ET.fromstring(controls.read(
            "android/app/src/inCar/res/layout/in_car_driving_overlay.xml"))
        ns = "{http://schemas.android.com/apk/res/android}"
        cluster = layout.find("LinearLayout")
        self.assertEqual("wrap_content", cluster.get(ns + "layout_width"))
        self.assertEqual("top|right", cluster.get(ns + "layout_gravity"))
        limit, speed = list(cluster)
        self.assertEqual("60dp", limit.get(ns + "layout_width"))
        self.assertEqual("72dp", speed.get(ns + "layout_width"))
        self.assertEqual("app.organicmaps.incar.InCarNavigationSpeedView", speed.tag)

        activity = controls.read("android/app/src/main/java/app/organicmaps/MwmActivity.java")
        driving = controls.read("android/app/src/main/java/app/organicmaps/incar/InCarDrivingUi.java")
        self.assertIn("mMapController.useExternalCompass();", activity)
        self.assertIn("InCarCompass.attach(this);", activity)
        self.assertIn("binding.speedCluster.setVisibility(snapshot.navigating ? View.GONE", driving)

        src = controls.read("android/app/src/main/java/app/organicmaps/incar/InCarCompass.java")
        self.assertIn("Framework.nativeTapCompass()", src)
        self.assertIn("Framework.nativeSetMapRotationListener(null)", src)
        self.assertNotIn("isNavigating()", src)
        self.assertNotIn("setVisibility(View.GONE)", src)
        start = src.index("  static void avoidControl(")
        body = src.index("{", start)
        depth, end = 1, body + 1
        while depth:
            depth += (src[end] == "{") - (src[end] == "}")
            end += 1
        method = src[start:end].replace("@NonNull ", "")
        harness = """class CompassPolicyTest {
static class Rect {
 int left,top,right,bottom;
 Rect(int l,int t,int r,int b){left=l;top=t;right=r;bottom=b;}
 int width(){return right-left;}
 int height(){return bottom-top;}
 void offset(int x,int y){left+=x;right+=x;top+=y;bottom+=y;}
 static boolean intersects(Rect a,Rect b){return a.left<b.right&&b.left<a.right&&a.top<b.bottom&&b.top<a.bottom;}
}
""" + method + """
public static void main(String[] args) {
 Rect map=new Rect(53,42,1227,700);
 Rect target=new Rect(1172,645,1227,700);
 avoidControl(target,map,new Rect(1080,50,1219,130),8);
 avoidControl(target,map,new Rect(53,42,1227,115),8);
 assert target.right==1227 && target.bottom==700;
 avoidControl(target,map,new Rect(53,624,1227,700),8);
 assert target.right==1227 && target.bottom==616;
 avoidControl(target,map,new Rect(1151,120,1227,624),8);
 assert target.right==1143 && target.bottom==616;
 Rect compact=new Rect(0,0,480,240);
 Rect button=new Rect(425,185,480,240);
 avoidControl(button,compact,new Rect(326,164,480,240),8);
 assert button.right==480 && button.bottom==156;
 avoidControl(button,compact,new Rect(404,0,480,160),8);
 assert button.right==396 && button.bottom==156;
 assert button.width()==55 && button.height()==55;
 Rect tight=new Rect(0,0,480,160);
 Rect dial=new Rect(425,105,480,160);
 avoidControl(dial,tight,new Rect(0,84,480,160),8);
 avoidControl(dial,tight,new Rect(340,0,480,72),8);
 assert dial.right==332 && dial.bottom==76;
}
}"""
        java = shutil.which("java")
        if not java:
            self.skipTest("Java unavailable: compass clearance NOT_RUN")
        if java:
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "CompassPolicyTest.java"
                path.write_text(harness)
                subprocess.run([java, "-ea", str(path)], check=True, timeout=30)

    def test_incar_overlay_visibility_and_occupancy_contracts(self):
        """Execute actual production state predicate and rectangle intersection."""
        quick = controls.read("android/app/src/main/java/app/organicmaps/incar/InCarQuickDestinationsUi.java")
        vis = controls.read("android/app/src/main/java/app/organicmaps/incar/InCarQuickDestinationsPolicy.java")
        occupied = controls.read("android/app/src/main/java/app/organicmaps/incar/InCarOverlayCoordinator.java")
        self.assertIn("mButtonsHidden = Boolean.TRUE.equals(hidden)", quick)
        self.assertIn("mBottomButtonsHidden = Boolean.TRUE.equals(hidden)", quick)
        self.assertIn("mOverflowDialogOpen = true", quick)
        self.assertIn("mOverflowDialogOpen = false", quick)
        self.assertIn("mImeVisible = imeVisible", quick)
        self.assertIn("!imeVisible && !mRoutingSheetOpen", quick)
        self.assertIn("private boolean isImeActive()", quick)
        self.assertIn("ViewCompat.getRootWindowInsets(owner)", quick)
        self.assertIn("WindowInsetsCompat.Type.ime()", quick)
        self.assertIn("getShowRoutingBottomSheet().observe(", quick)
        self.assertIn("final int availablePx = Math.max(0, parentHeight - topReserved - bottomMargin)", quick)
        self.assertNotIn("Math.max(minimum, parentHeight - topReserved - bottomMargin)", quick)
        sizing = controls.read("android/app/src/main/java/app/organicmaps/incar/InCarDialogSizing.java")
        self.assertIn("InCarSettingsStore.controlsOnLeft(activity) ? Gravity.LEFT : Gravity.RIGHT", sizing)
        self.assertIn("RoutingController.get().isPlanning()", quick)
        self.assertIn("InCarOverlayCoordinator.measureQuickColumn(", quick)
        self.assertIn("InCarOverlayCoordinator.measure(mActivity, left, side, cell)", quick)
        self.assertNotIn("InCarOverlayCoordinator.measure(mActivity, left, currentActionSizePx())", quick)
        self.assertNotIn("mRoot.bringToFront()", quick)
        self.assertIn("getGlobalVisibleRect(rect)", occupied)
        self.assertIn("R.id.routing_bottom_buttons", occupied)
        self.assertIn("R.id.nav_bottom_frame", occupied)
        self.assertIn("R.id.nav_next_turn_container", occupied)
        activity = controls.read("android/app/src/main/java/app/organicmaps/MwmActivity.java")
        self.assertIn("R.id.in_car_quick_destinations_container", activity)
        self.assertIn("InCarSettingsStore.controlsOnLeft(this)", activity)
        self.assertIn("mActivity.updateBottomWidgetsOffset(0)", quick)
        self.assertIn("placePageViewport(", occupied)
        self.assertIn("boundedViewport(", occupied)
        place = controls.read("android/app/src/main/java/app/organicmaps/widget/placepage/PlacePageUtils.java")
        self.assertIn("InCarOverlayCoordinator.placePageViewport(", place)
        self.assertIn("models.get(SearchPageViewModel.class).getSearchEnabled()", place)
        self.assertIn("models.get(PlacePageViewModel.class).getMapObject()", place)
        self.assertIn("models.get(RoutingPlanViewModel.class).getShowRoutingBottomSheet()", place)
        plan = controls.read("android/app/src/main/java/app/organicmaps/routing/RoutingPlanFragment.java")
        self.assertIn("PlacePageUtils.updateMapViewport(mapRoot,", plan)
        self.assertIn("Map.isEngineCreated()", place)
        self.assertIn("mapView.getSurfaceFrameWidth() != mapView.getWidth()", place)
        self.assertIn("mapView.getLastAppliedSurfaceWidth() != mapView.getWidth()", place)
        self.assertIn("RoutingController.get().isNavigating()", place)
        self.assertIn("Framework.nativeSetVisibleRect(rect.left, rect.top, rect.right, rect.bottom)", place)
        self.assertIn("usableColumnHeight(", occupied)
        camera = controls.read("android/app/src/main/java/app/organicmaps/maplayer/MapButtonsController.java")
        self.assertIn("InCarOverlayCoordinator.usableColumnHeight(", camera)
        self.assertIn("mCameraOccupancyListener = () ->", camera)
        self.assertNotIn("if (available <= 0)\n      return;", camera)
        self.assertIn("final boolean horizontal = available < cellHeight * 4 + divider * 3;", camera)
        self.assertIn("usableWidth >= cellWidth * 4 + divider * 3", camera)
        self.assertIn("final int targetVisibility = fits ? View.VISIBLE : View.GONE;", camera)
        self.assertIn("if (!fits)", camera)
        self.assertIn("camera.isShown() && camera.getWidth() > camera.getHeight()", quick)
        self.assertIn("removeOnGlobalLayoutListener(mCameraOccupancyListener)", camera)
        self.assertIn("R.id.nav_speed_limit", occupied)
        self.assertIn("R.id.in_car_nav_speed", occupied)
        self.assertIn("measureQuickColumn(", occupied)
        self.assertIn("mOccupiedRegionListener = () ->", quick)
        self.assertIn("removeOnGlobalLayoutListener(mOccupiedRegionListener)", quick)
        self.assertIn("mContainer.getChildAt(i * 2) != rendered.get(i)", quick)
        self.assertIn("if (changed)", quick)
        self.assertIn("if (!(raw instanceof LinearLayout.LayoutParams) || params.width != size || params.height != size)", quick)
        self.assertIn("mContainer.getChildAt(i * 2 + 1)", quick)
        self.assertIn("dividerParams.width != width", quick)
        self.assertIn("final InCarOverlayCoordinator.Snapshot occupied = measureCandidateOccupancy()", quick)
        self.assertIn("private void showFuelChargingChoice()", quick)
        self.assertIn("mOverflowDialogOpen = true", quick)
        java = shutil.which("java")
        if not java:
            self.skipTest("Java source launcher unavailable")
        method_start = vis.index("  public static boolean shouldShowSurface(boolean inCarFlavor, boolean searchOpen, boolean placePageOpen,")
        body_start = vis.index("{", method_start)
        depth, end = 1, body_start + 1
        while depth:
            depth += (vis[end] == "{") - (vis[end] == "}")
            end += 1
        method = vis[method_start:end]
        rect_start = occupied.index("  public static boolean overlapsColumn(")
        rect_body = occupied.index("{", rect_start)
        depth, rect_end = 1, rect_body + 1
        while depth:
            depth += (occupied[rect_end] == "{") - (occupied[rect_end] == "}")
            rect_end += 1
        rect_method = occupied[rect_start:rect_end].replace("@NonNull ", "")
        cap_start = occupied.index("  public static int usableColumnHeight(")
        cap_body = occupied.index("{", cap_start)
        depth, cap_end = 1, cap_body + 1
        while depth:
            depth += (occupied[cap_end] == "{") - (occupied[cap_end] == "}")
            cap_end += 1
        cap_method = occupied[cap_start:cap_end]
        viewport_start = occupied.index("  static int[] boundedViewport(")
        viewport_body = occupied.index("{", viewport_start)
        depth, viewport_end = 1, viewport_body + 1
        while depth:
            depth += (occupied[viewport_end] == "{") - (occupied[viewport_end] == "}")
            viewport_end += 1
        viewport_method = occupied[viewport_start:viewport_end]
        harness = """class OverlayPolicyTest {
static class Rect {int left,right; Rect(int l,int r){left=l;right=r;}}
""" + method + "\n" + rect_method + "\n" + cap_method + "\n" + viewport_method + """
public static void main(String[] args) {
  for (int mask=0;mask<256;mask++) {
    boolean car=(mask&1)!=0,search=(mask&2)!=0,place=(mask&4)!=0;
    boolean planning=(mask&8)!=0,nav=(mask&16)!=0,buttons=(mask&32)!=0;
    boolean bottom=(mask&64)!=0,modal=(mask&128)!=0;
    boolean expected=car&&!search&&!place&&!modal&&(nav||(!planning&&!buttons&&!bottom));
    assert shouldShowSurface(car,search,place,planning,nav,buttons,bottom,modal)==expected;
  }
  assert overlapsColumn(new Rect(10,30),29,40);
  assert !overlapsColumn(new Rect(10,30),30,40);
  assert !overlapsColumn(new Rect(40,50),10,40);
  assert overlapsColumn(new Rect(0,100),10,40);
  assert usableColumnHeight(410,480,120,76)==284;
  assert usableColumnHeight(410,480,180,76)==224;
  assert usableColumnHeight(410,480,350,140)==0;
  assert usableColumnHeight(200,480,0,0)==200;
  assert usableColumnHeight(200,480,-15,-5)==200;
  assert java.util.Arrays.equals(boundedViewport(1280,720,0,0,1280,540,100),new int[]{0,0,1280,540});
  assert java.util.Arrays.equals(boundedViewport(1280,720,0,0,1110,500,100),new int[]{0,0,1110,500});
  assert java.util.Arrays.equals(boundedViewport(1280,720,190,0,1280,520,100),new int[]{190,0,1280,520});
  assert java.util.Arrays.equals(boundedViewport(1280,720,0,0,1280,80,100),new int[]{0,0,1280,100});
  assert java.util.Arrays.equals(boundedViewport(1280,720,1200,0,1280,620,100),new int[]{1180,0,1280,620});
  assert java.util.Arrays.equals(boundedViewport(1280,720,-4,-10,1400,820,100),new int[]{0,0,1280,720});
}
}"""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "OverlayPolicyTest.java"
            path.write_text(harness)
            subprocess.run([java, "-ea", str(path)], check=True, timeout=30)

    def test_incar_quick_zero_capacity_and_overflow_are_actual_policy(self):
        """Execute production compact policy at and below the 55dp interaction floor."""
        src = controls.read("android/app/src/main/java/app/organicmaps/incar/InCarQuickDestinationsLayoutPolicy.java")
        java = shutil.which("java")
        if not java:
            self.skipTest("Java source launcher unavailable")
        methods = []
        for kind, name in (("int", "requiredHeightDp"), ("int", "maxVisibleActions"),
                           ("int", "navigationActionSizeDp"), ("int", "directActionCountForCapacity"),
                           ("boolean", "shouldShowMore")):
            match = re.search(r"  static " + kind + " " + name + r"\([^)]*\)\s*\{", src)
            self.assertIsNotNone(match, name)
            start = src.index("{", match.start())
            depth, end = 1, start + 1
            while depth:
                depth += (src[end] == "{") - (src[end] == "}")
                end += 1
            methods.append(src[match.start():end])
        harness = (
            "class QuickCapacityTest {\n"
            "static final int NAVIGATION_ACTION_COUNT=4;\n"
            "static final int PREFERRED_ACTION_SIZE_DP=69;\n"
            "static final int MIN_ACTION_SIZE_DP=69;\n"
            "static final int EXTRA_COMPACT_ACTION_SIZE_DP=55;\n"
            "static final int MIN_ACTION_GAP_DP=1;\n"
            "static final int PREFERRED_ACTION_GAP_DP=1;\n"
            + "\n".join(methods) +
            "\npublic static void main(String[] args) {\n"
            " assert maxVisibleActions(-1,55,1)==0;\n"
            " assert maxVisibleActions(0,55,1)==0;\n"
            " assert maxVisibleActions(54,55,1)==0;\n"
            " assert maxVisibleActions(55,55,1)==1;\n"
            " assert maxVisibleActions(110,55,1)==1;\n"
            " assert maxVisibleActions(111,55,1)==2;\n"
            " assert navigationActionSizeDp(278)==55;\n"
            " assert navigationActionSizeDp(279)==69;\n"
            " assert directActionCountForCapacity(0,4,0)==0;\n"
            " assert directActionCountForCapacity(1,4,0)==0;\n"
            " assert shouldShowMore(1,4,0,4);\n"
            " assert directActionCountForCapacity(2,4,0)==1;\n"
            " assert shouldShowMore(2,4,1,3);\n"
            " assert directActionCountForCapacity(4,3,0)==3;\n"
            " assert !shouldShowMore(4,3,3,0);\n"
            "}\n}\n")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "QuickCapacityTest.java"
            path.write_text(harness)
            subprocess.run([java, "-ea", str(path)], check=True, timeout=30)

    def test_unknown_compiled_colour_references_report_a_validation_error(self):
        from tools.ci import verify_in_car_light_palette as palette
        dump = ROOT / "data/drules_in_car.txt"
        original_read = Path.read_text
        source = original_read(dump)
        patterns = (
            r"(type amenity-fuel\n.*?    caption primary\[[^]]*?color=)c\d+",
            r"(type amenity-fuel\n.*?    caption primary\[[^]]*?stroke=)c\d+",
            r"(type highway-primary\n.*?    path_text primary\[[^]]*?color=)c\d+",
            r"(type building-address\n.*?    caption primary\[[^]]*?color=)c\d+",
            r"(^  Route )c\d+",
        )
        for pattern in patterns:
            with self.subTest(pattern=pattern):
                malformed, count = re.subn(pattern, r"\g<1>c999999", source, count=1, flags=re.S | re.M)
                self.assertEqual(count, 1)
                def read(path, *args, **kwargs):
                    return malformed if path == dump else original_read(path, *args, **kwargs)
                with patch.object(Path, "read_text", read):
                    with self.assertRaisesRegex(palette.VerificationError, "unknown colour reference c999999"):
                        palette.verify_compiled_feature_captions(ROOT)

    def test_mixed_highway_types_keep_one_native_caption_owner(self):
        compiler = shutil.which("g++")
        if not compiler:
            self.skipTest("C++ compiler unavailable: overlay ownership NOT_RUN")
        source = controls.read("libs/drape_frontend/stylist.cpp")
        # Execute the production selection/filter block, not a parallel ownership policy.
        selection = source.split("  feature::TypesHolder const types(f);", 1)[1].split(
            "  feature::FilterRulesByRuntimeSelector", 1)[0]
        selection = "  feature::TypesHolder const types(f);" + selection
        priorities = {}
        current = ""
        for line in (ROOT / "data/drules_in_car.txt").read_text().splitlines():
            if line.startswith("type "):
                current = line[5:]
            if line.startswith(("    caption", "    path_text", "    symbol", "    shield")):
                match = re.search(r"priority=(-?\d+)", line)
                if match:
                    priorities[current] = max(priorities.get(current, -2147483648), int(match[1]))
        cases = [(priorities[road], priorities[other])
                 for road in ("highway-primary", "highway-service")
                 for other in ("railway-rail-tourism", "waterway-river")]
        harness = r'''#include <cassert>
#include <cstdint>
#include <vector>
#include <limits>
#include <utility>
namespace drule { enum Kind { line, area, caption, pathtext, symbol, shield };
struct Key { int owner; Kind m_type; bool m_hatching=false; }; using KeysT=std::vector<Key>; }
struct FeatureType { std::vector<uint32_t> types; };
namespace feature { struct TypesHolder {
 std::vector<uint32_t> ts; TypesHolder(FeatureType &f):ts(f.types){}
 size_t Size() const{return ts.size();} uint32_t front() const{return ts.front();}
 auto begin() const{return ts.begin();} auto end() const{return ts.end();} int GetGeomType() const{return 1;}
}; }
struct Object { int id=0,priority=0; int GetMaxOverlaysPriority() const{return priority;}
 void GetSuitable(int,int,drule::KeysT &keys) const {keys.push_back({id,drule::line});keys.push_back({id,drule::pathtext});} };
struct Classificator { Object objects[3]; Object const *GetObject(uint32_t t) const{return &objects[t];} };
Classificator cl; Classificator const &classif(){return cl;} Classificator const &GetOutdoorClassif(){return cl;}
struct IsHatchingTerritoryChecker {static IsHatchingTerritoryChecker Instance(){return {};}
 bool operator()(uint32_t) const{return false;} };
drule::KeysT select(FeatureType &f, uint8_t zoomLevel, bool forceOutdoorStyle) {''' + selection + r'''return keys;}
int main(){
 for(auto p:std::vector<std::pair<int,int>>{''' + ",".join("{" + str(a) + "," + str(b) + "}" for a, b in cases) + r'''}){
  cl.objects[1]={1,p.first};cl.objects[2]={2,p.second};assert(p.first>p.second);
  for(auto ts:std::vector<std::vector<uint32_t>>{{1,2},{2,1}}){
   FeatureType f{ts};auto keys=select(f,18,false);int overlays=0,lines=0;
   for(auto k:keys){if(k.m_type==drule::pathtext){++overlays;assert(k.owner==1);}else ++lines;}
   assert(overlays==1 && lines==2); // Other-type geometry survives; its caption cannot override the highway.
  }
 }
}'''
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Path(tmp) / "ownership.cpp"
            binary = Path(tmp) / "ownership"
            fixture.write_text(harness)
            subprocess.run([compiler, "-std=c++17", str(fixture), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_production_countdown_dispatch_and_interruption_boundaries(self):
        runtime = shutil.which("java")
        if not runtime:
            self.skipTest("Java unavailable: countdown coordinator NOT_RUN")
        # Compile the whole production coordinator/policy. Only Android clock, queue, view and
        # lifecycle services are fixtures: advancing the clock runs callbacks without sleeping.
        files = {
            "android/os/Looper.java": "package android.os; public class Looper { public static Looper getMainLooper(){return new Looper();} }",
            "android/os/SystemClock.java": "package android.os; public class SystemClock { public static long now; public static long elapsedRealtime(){return now;} }",
            "android/os/Handler.java": r'''package android.os; import java.util.*;
public class Handler {
 public static final Map<Runnable,Long> pending=new LinkedHashMap<>();
 public Handler(Looper l) {} public void removeCallbacks(Runnable r){pending.remove(r);}
 public void post(Runnable r){postDelayed(r,0);} public void postDelayed(Runnable r,long delay){pending.put(r,SystemClock.now+delay);}
 public static void advance(long now){SystemClock.now=now;
  for(int bounded=0; bounded<100; ++bounded){Runnable ready=null;
   for(var e:pending.entrySet()) if(e.getValue()<=now){ready=e.getKey();break;}
   if(ready==null)return; pending.remove(ready); ready.run();
  } throw new AssertionError("unbounded callbacks");
 }
}''',
            "android/os/PowerManager.java": "package android.os; public class PowerManager { public boolean interactive=true; public boolean isInteractive(){return interactive;} }",
            "android/content/Context.java": "package android.content; public class Context { public static final String POWER_SERVICE=\"power\"; }",
            "android/graphics/Rect.java": "package android.graphics; public class Rect { public int w,h; public int width(){return w;} public int height(){return h;} }",
            "android/view/View.java": r'''package android.view; import android.graphics.Rect;
public class View {
 public boolean shown=true, enabled=true; public int w=100,h=60,clicks; public Runnable click=()->{};
 public boolean isShown(){return shown;} public boolean isEnabled(){return enabled;}
 public boolean getGlobalVisibleRect(Rect r){r.w=w;r.h=h;return shown;}
 public int getWidth(){return w;} public int getHeight(){return h;} public View getRootView(){return this;}
 public void performClick(){++clicks;click.run();}
}''',
            "androidx/lifecycle/ViewModel.java": "package androidx.lifecycle; public class ViewModel {}",
            "androidx/lifecycle/ViewModelProvider.java": r'''package androidx.lifecycle;
public class ViewModelProvider { public ViewModelProvider(Object o){} public <T> T get(Class<T> c){try{return c.getDeclaredConstructor().newInstance();}catch(Exception e){throw new RuntimeException(e);}} }''',
            "androidx/lifecycle/Lifecycle.java": r'''package androidx.lifecycle;
public class Lifecycle { public enum State { CREATED, RESUMED; public boolean isAtLeast(State s){return ordinal()>=s.ordinal();} }
 public State state=State.RESUMED; public State getCurrentState(){return state;} }''',
            "app/organicmaps/MwmActivity.java": r'''package app.organicmaps;
public class MwmActivity {
 public boolean focus=true,touch=false; public final androidx.lifecycle.Lifecycle life=new androidx.lifecycle.Lifecycle();
 public final android.os.PowerManager power=new android.os.PowerManager();
 public static class Fragments { public boolean saved; public boolean isStateSaved(){return saved;} }
 public final Fragments fragments=new Fragments();
 public boolean hasWindowFocus(){return focus;} public boolean isInCarTouchActive(){return touch;}
 public androidx.lifecycle.Lifecycle getLifecycle(){return life;} public Object getSystemService(String s){return power;}
 public Fragments getSupportFragmentManager(){return fragments;}
}''',
            "app/organicmaps/incar/InCarSettingsStore.java": "package app.organicmaps.incar; public class InCarSettingsStore { public static int delay=10; public static int getAutomaticNavigationActionDelaySeconds(Object o){return delay;} }",
            "CountdownTest.java": r'''import android.os.*; import android.view.View;
import app.organicmaps.*; import app.organicmaps.incar.*;
public class CountdownTest {
 static void check(boolean b){if(!b)throw new AssertionError();}
 public static void main(String[] args){
  for(int delay:new int[]{2,3,5,10,15,20,30}){
   Handler.pending.clear(); SystemClock.now=0; InCarSettingsStore.delay=delay;
   MwmActivity a=new MwmActivity(); View go=new View(), start=new View();
   InCarNavigationCountdown c=new InCarNavigationCountdown(a); final int[] progress={-1};
   go.click=()->c.arm("START",1,start,()->true,s->progress[0]=s);
   c.arm("GO_TO",1,go,()->true,s->progress[0]=s);
   Handler.advance(0); check(progress[0]==delay && c.hasPendingAction());
   Handler.advance(delay*1000-1); check(go.clicks==0);
   Handler.advance(delay*1000+200); check(go.clicks==1 && start.clicks==0);
   Handler.advance(2*delay*1000+400); check(go.clicks==1 && start.clicks==1);
   Handler.advance(100000); check(start.clicks==1 && Handler.pending.isEmpty() && !c.hasPendingAction());
   c.arm("GO_TO",1,go,()->true,s->{}); Handler.advance(100000); check(go.clicks==1);
  }
  // Every interruption cancels dispatch and consumes the generation; a new one can still arm.
  for(int interruption=0;interruption<8;++interruption){
   Handler.pending.clear(); SystemClock.now=0; InCarSettingsStore.delay=2;
   MwmActivity a=new MwmActivity(); View v=new View(); boolean[] eligible={true};
   InCarNavigationCountdown c=new InCarNavigationCountdown(a);
   c.arm("START",1,v,()->eligible[0],s->{}); Handler.advance(0);
   switch(interruption){case 0:a.focus=false;break;case 1:a.life.state=androidx.lifecycle.Lifecycle.State.CREATED;break;
    case 2:a.power.interactive=false;break;case 3:v.w++;break;case 4:v.shown=false;break;
    case 5:v.enabled=false;break;case 6:eligible[0]=false;break;case 7:c.cancel();break;}
   Handler.advance(2200); check(v.clicks==0 && Handler.pending.isEmpty());
   a.focus=true;a.life.state=androidx.lifecycle.Lifecycle.State.RESUMED;a.power.interactive=true;
   v.shown=true;v.enabled=true;eligible[0]=true;
   c.arm("START",1,v,()->true,s->{}); Handler.advance(5000);check(v.clicks==0);
   c.arm("START",2,v,()->true,s->{}); Handler.advance(5000);Handler.advance(7200);check(v.clicks==1);
  }
  Handler.pending.clear(); SystemClock.now=0; MwmActivity a=new MwmActivity(); View v=new View();
  InCarNavigationCountdown c=new InCarNavigationCountdown(a); a.touch=true;
  c.arm("GO_TO",1,v,()->true,s->{});Handler.advance(0);Handler.advance(1000);check(v.clicks==0);
  a.touch=false;Handler.advance(1500);Handler.advance(3400);check(v.clicks==0);
  Handler.advance(3700);check(v.clicks==1); // Full delay starts only after selection touch completes.
 }
}'''
        }
        for name in ("InCarNavigationCountdown", "InCarNavigationCountdownPolicy"):
            files[f"app/organicmaps/incar/{name}.java"] = controls.read(
                f"android/app/src/main/java/app/organicmaps/incar/{name}.java")
        with tempfile.TemporaryDirectory() as tmp:
            sources = []
            for path, content in files.items():
                target = Path(tmp) / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content)
                sources.append(str(target))
            compiler = Path(tmp) / "Compile.java"
            compiler.write_text("class Compile { public static void main(String[] a) { "
                                "System.exit(javax.tools.ToolProvider.getSystemJavaCompiler().run(null, null, null, a)); }}")
            subprocess.run([runtime, str(compiler), "-d", tmp, *sources], check=True)
            subprocess.run([runtime, "-cp", tmp, "CountdownTest"], check=True)

    def test_incar_saved_places_cannot_be_restored_by_visibility_updates(self):
        runtime = shutil.which("java")
        if not runtime:
            self.skipTest("Java unavailable: production visibility dispatch NOT_RUN")
        production = controls.read("android/app/src/main/java/app/organicmaps/maplayer/MapButtonsController.java")
        policy = controls.method_body(production, "static boolean shouldSuppressLegacyButton(")
        dispatch = controls.method_body(production, "public void showButton(boolean show, MapButtons button)")
        # Execute production dispatch, including focus/accessibility setters, against a small View seam.
        harness = r'''import java.util.*;
class View {
 static final int IMPORTANT_FOR_ACCESSIBILITY_NO_HIDE_DESCENDANTS=4, IMPORTANT_FOR_ACCESSIBILITY_AUTO=0;
 boolean visible=true, clickable=true, focusable=true; int accessibility;
 void setClickable(boolean v) { clickable=v; } void setFocusable(boolean v) { focusable=v; }
 void setImportantForAccessibility(int v) { accessibility=v; }
}
class FloatingActionButton extends View {}
class UiUtils { static void showIf(boolean show, View v) { v.visible=show; } }
class BuildConfig { static boolean IS_IN_CAR=true; }
class Config { static boolean showZoomButtons() { return true; } }
class TrackRecorder { static boolean nativeIsTrackRecordingEnabled() { return false; } }
class Value { LayoutMode mode; LayoutMode getValue() { return mode; } }
class Model { Value value=new Value(); Value getLayoutMode() { return value; } }
enum LayoutMode { regular, planning, navigation }
enum MapButtons { zoom, toggleMapLayer, myPosition, search, bookmarks, recenterPosition, menu, trackRecordingStatus }
class Position { void showButton(boolean show) {} }
class Wheel { void show(boolean show) {} }
class Controller {
 Map<MapButtons, View> mButtonsMap=new HashMap<>(); Model mMapButtonsViewModel=new Model();
 View mToggleMapLayerButton; Position mNavMyPosition; Wheel mSearchWheel=new Wheel();
 boolean isInNavigationMode() { return false; } void animateIconBlinking(boolean active, FloatingActionButton v) {}
 static boolean shouldSuppressLegacyButton(boolean inCar, LayoutMode mode, MapButtons button) {''' + policy + r'''}
 void showButton(boolean show, MapButtons button) {''' + dispatch + r'''}
}
public class VisibilityTest {
 static void check(boolean condition) { if (!condition) throw new AssertionError(); }
 public static void main(String[] args) {
  for (boolean inCar : new boolean[]{true, false}) {
   BuildConfig.IS_IN_CAR=inCar;
   // A fresh controller represents initial inflation and each fragment replacement.
   for (int replacement=0; replacement<3; ++replacement) {
    Controller c=new Controller(); View places=new View(), search=new View(), menu=new View();
    c.mButtonsMap.put(MapButtons.bookmarks,places); c.mButtonsMap.put(MapButtons.search,search);
    c.mButtonsMap.put(MapButtons.menu,menu);
    for (LayoutMode mode : new LayoutMode[]{null, LayoutMode.regular, LayoutMode.planning,
          LayoutMode.navigation, LayoutMode.regular}) {
     c.mMapButtonsViewModel.value.mode=mode;
     // Repeat requests model initial setup, LiveData delivery, and visibility/layout refresh.
     for (int refresh=0; refresh<3; ++refresh) {
      c.showButton(false,MapButtons.bookmarks); c.showButton(true,MapButtons.bookmarks);
      c.showButton(true,MapButtons.search); c.showButton(true,MapButtons.menu);
      check(places.visible==!inCar);
      check(places.clickable==!inCar && places.focusable==!inCar);
      check(places.accessibility==(inCar?4:0));
      check(search.visible==!(inCar && mode==LayoutMode.navigation)); check(menu.visible);
     }
    }
   }
  }
 }
}'''
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "VisibilityTest.java"
            source.write_text(harness)
            compiler = Path(tmp) / "Compile.java"
            compiler.write_text("class Compile { public static void main(String[] a) { "
                                "System.exit(javax.tools.ToolProvider.getSystemJavaCompiler().run(null, null, null, a)); }}")
            subprocess.run([runtime, str(compiler), "-d", tmp, str(source)], check=True)
            subprocess.run([runtime, "-cp", tmp, "VisibilityTest"], check=True)

    def test_shared_camera_symbol_and_safe_activity_teardown(self):
        import xml.etree.ElementTree as ET
        resources = ET.parse(ROOT / "android/app/src/main/res/values/in_car_shared_fallbacks.xml").getroot()
        self.assertTrue(any(item.tag == "item" and item.get("type") == "id"
                            and item.get("name") == "in_car_camera_view_recenter" for item in resources))
        activity = controls.read("android/app/src/main/java/app/organicmaps/MwmActivity.java")
        base = controls.read("android/app/src/main/java/app/organicmaps/base/BaseMwmFragmentActivity.java")
        self.assertIn("protected final void onDestroy()", base)
        self.assertNotIn("protected void onDestroy()", activity)
        teardown = controls.method_body(activity, "protected void onSafeDestroy()")
        self.assertIn("cancelInCarNavigationCountdown();", teardown)
        self.assertIn("super.onSafeDestroy();", teardown)

    def test_current_contract(self):
        controls.verify_my_position()
        controls.verify_track_recording()

    def test_renderer_camera_toggle_uses_actual_presentation_and_recenter_result(self):
        compiler = shutil.which("g++")
        if compiler is None:
            self.skipTest("C++ compiler unavailable: native camera NOT_RUN")
        production = controls.read("libs/drape_frontend/frontend_renderer.cpp")
        body = controls.method_body(production, "bool FrontendRenderer::ToggleCameraViewAndRecenter()")
        permission = controls.method_body(production, "void FrontendRenderer::ApplyPerspectivePermission(bool allowed)")
        session = controls.method_body(controls.read("libs/drape_frontend/frontend_renderer.hpp"),
                                       "void SetDrivingView(bool enabled, bool autoReturn, bool recenter)")
        harness = r"""#include <cassert>
#include <memory>
struct SetAutoPerspectiveEvent { bool p; explicit SetAutoPerspectiveEvent(bool v):p(v){} };
template<typename T, typename... Args> auto make_unique_dp(Args&&... args) { return std::make_unique<T>(std::forward<Args>(args)...); }
struct Screen { bool tilted=false; bool isPerspective() const { return tilted; }
 bool isAutoPerspective() const { return false; } };
struct Stream { Screen screen; const Screen & GetCurrentScreen() const { return screen; }
 void DiscardPendingAutoPerspective() {}
 void ApplyCameraPresentation(bool p) { screen.tilted=p; } };
struct Position { bool routing=false, fresh=true; int calls=0, mode=3;
 bool IsInRouting() const { return routing; }
 void SetDrivingView(bool, bool, bool) {}
 void EnablePerspectiveInRouting(bool) {}
 bool RecenterPreservingMode() { ++calls; return fresh; } };
struct Renderer {
 Stream m_userEventStream; Position position; Position *m_myPositionController=&position;
 bool m_enablePerspectiveInNavigation=true, m_manualCameraPresentation=false, m_cameraDrivingSession=false;
 bool m_fastCameraAcquisitionPending=false, m_firstDrivingCoursePending=false;
 void AddUserEvent(std::unique_ptr<SetAutoPerspectiveEvent> e) { m_userEventStream.ApplyCameraPresentation(e->p); }
 void DisablePerspective() { m_userEventStream.ApplyCameraPresentation(false); }
 void driving(bool enabled, bool autoReturn, bool recenter) {""" + session + r"""}
 void permit(bool allowed) {""" + permission + r"""}
 bool toggle() {""" + body + r"""}
};
int main() {
 Renderer r;
 assert(r.toggle() && r.m_userEventStream.screen.tilted && r.position.calls==1);
 assert(r.toggle() && !r.m_userEventStream.screen.tilted && r.position.calls==2);
 assert(r.position.mode==3 && r.m_manualCameraPresentation);
 r.position.fresh=false;
 assert(!r.toggle() && r.m_userEventStream.screen.tilted && r.position.calls==3);
 r.position.routing=true; r.m_enablePerspectiveInNavigation=false;
 assert(!r.toggle() && !r.m_userEventStream.screen.tilted && r.position.mode==3);
 assert(!r.toggle() && !r.m_userEventStream.screen.tilted);
 Renderer session;
 session.driving(true, true, false);
 assert(session.m_fastCameraAcquisitionPending && session.m_firstDrivingCoursePending);
 assert(session.m_userEventStream.screen.tilted);
 session.toggle(); assert(!session.m_userEventStream.screen.tilted && session.m_manualCameraPresentation);
 session.driving(true, true, false);
 assert(!session.m_userEventStream.screen.tilted && session.m_manualCameraPresentation);
 session.driving(false, true, false);
 assert(!session.m_fastCameraAcquisitionPending && !session.m_firstDrivingCoursePending);
 assert(!session.m_manualCameraPresentation && !session.m_userEventStream.screen.tilted);
 session.driving(true, true, false); assert(session.m_userEventStream.screen.tilted);
 session.position.routing=true;
 session.toggle(); assert(!session.m_userEventStream.screen.tilted);
 session.permit(true); assert(!session.m_userEventStream.screen.tilted && session.m_manualCameraPresentation);
 session.toggle(); assert(session.m_userEventStream.screen.tilted);
 session.permit(false); assert(!session.m_userEventStream.screen.tilted && !session.m_manualCameraPresentation);
 session.permit(false); assert(!session.m_userEventStream.screen.tilted);
 session.permit(true); assert(session.m_userEventStream.screen.tilted);
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "camera.cpp"
            binary = Path(tmp) / "camera"
            source.write_text(harness)
            compiled = subprocess.run([compiler, "-std=c++17", str(source), "-o", str(binary)],
                                      capture_output=True, text=True)
            self.assertEqual(0, compiled.returncode, compiled.stderr)
            subprocess.run([str(binary)], check=True)

    def test_recovered_fix_reaches_one_shot_camera_acquisition(self):
        compiler = shutil.which("c++") or shutil.which("g++")
        if not compiler:
            self.skipTest("C++ compiler unavailable: location/camera integration NOT_RUN")
        renderer = controls.read("libs/drape_frontend/frontend_renderer.cpp")
        loss = renderer.split("case ChangeMyPositionModeMessage::LoseLocation:", 1)[1].split("    default:", 1)[0]
        gps = renderer.split("    auto const & fix = msg->GetInfo();", 1)[1].split(
            "    location::RouteMatchingInfo const & info", 1)[0]
        follow = controls.method_body(renderer, "void FrontendRenderer::ChangeModelView(double autoScale,")
        drag = controls.method_body(renderer, "void FrontendRenderer::OnDragStarted()")
        position = controls.read("libs/drape_frontend/my_position_controller.cpp")
        reacquire = controls.method_body(position, "bool MyPositionController::NeedsDrivingCameraReacquisition(location::GpsInfo const & info) const")
        course = controls.method_body(position, "bool MyPositionController::HasReliableDrivingCourse(location::GpsInfo const & info) const")
        stale_interval = re.search(r"double const kMaxUpdateLocationInvervalSec = [^;]+;", position).group(0)
        harness = r"""#include <cassert>
#include <functional>
#include <memory>
#include "drape_frontend/my_position_driving_policy.hpp"
#include "drape_frontend/current_position_freshness.hpp"
namespace driving_policy = df::driving_policy;
using TAnimationCreator = int;
int64_t fakeNow=100000000000;
int64_t PositionClockNanos(){return fakeNow;}
""" + stale_interval + r"""
struct Fix { bool speed=true, bearing=false; double m_speed=0, m_bearing=90, m_speedAccuracy=-1, m_bearingAccuracy=-1;
 double m_timestamp=100.0, m_monotonicTimestamp=100.0;
 bool HasMonotonicTimestamp() const {return m_monotonicTimestamp>0;}
 bool HasSpeed() const{return speed;} bool HasBearing() const{return bearing;} };
struct Message { Fix fix; Fix const& GetInfo(){return fix;} bool IsNavigable(){return false;} };
struct Position {
 bool routing=false, m_positionIsObsolete=false, m_isPositionAssigned=true;
 bool m_isDrivingView=true, m_needBlockAutoZoom=false;
 location::EMyPositionMode m_mode=location::FollowAndRotate;
 int64_t m_lastRecenterObservationNanos=fakeNow;
 int losses=0; std::function<void()> apply;
 bool NeedsDrivingCameraReacquisition(Fix const & info) const {""" + reacquire + r"""}
 bool HasReliableDrivingCourse(Fix const & info) const {""" + course.replace("m_isInRouting", "routing") + r"""}
 bool IsInRouting() const {return routing;} void LoseLocation(){losses++;} void DragStarted(){m_mode=location::NotFollow;}
 void OnLocationUpdate(Fix const&,bool,int){apply();m_positionIsObsolete=false;m_lastRecenterObservationNanos=fakeNow;}
};
struct Stream { int GetCurrentScreen(){return 0;} };
struct FollowAndRotateEvent {
 bool fast; FollowAndRotateEvent(m2::PointD const&,m2::PointD const&,double,double,int,bool f):fast(f){}
};
template<class T,class... A> auto make_unique_dp(A&&... a){return std::make_unique<T>(std::forward<A>(a)...);}
struct Renderer {
 Position position; Position* m_myPositionController=&position; Stream m_userEventStream;
 bool m_cameraDrivingSession=true, m_fastCameraAcquisitionPending=false, m_firstDrivingCoursePending=false;
 int fastEvents=0, normalEvents=0;
 Renderer(){position.apply=[this]{ChangeModelView(1,{},0,{},0);};}
 void AddUserEvent(std::unique_ptr<FollowAndRotateEvent> e){e->fast?fastEvents++:normalEvents++;}
 void loss(){do {""" + loss + r"""} while(false);}
 void gps(Message* msg){auto const & fix=msg->GetInfo();""" + gps + r"""}
 void drag(){""" + drag + r"""}
 void ChangeModelView(double autoScale,m2::PointD const& userPos,double azimuth,
                      m2::PointD const& pxZero,TAnimationCreator const& parallelAnimCreator){""" + follow + r"""}
};
int main(){
 Renderer r; Message msg;
 r.loss(); assert(r.position.losses==1);
 r.gps(&msg); assert(r.fastEvents==1 && r.m_firstDrivingCoursePending);
 r.gps(&msg); assert(r.fastEvents==1 && r.normalEvents==1);
 msg.fix.bearing=true; msg.fix.m_speed=6.0/3.6;
 fakeNow+=1000000000;msg.fix.m_timestamp=101;
 r.gps(&msg); assert(r.fastEvents==2 && !r.m_firstDrivingCoursePending);
 r.gps(&msg); assert(r.fastEvents==2 && r.normalEvents==2);
 // Fresh course is required before spending the one-shot bearing acquisition.
 Renderer quality;quality.m_firstDrivingCoursePending=true;
 quality.position.m_lastRecenterObservationNanos=fakeNow-1000000000;
 msg.fix.m_bearingAccuracy=60;quality.gps(&msg);assert(quality.fastEvents==0&&quality.m_firstDrivingCoursePending);
 fakeNow+=1000000000;msg.fix.m_timestamp=102;msg.fix.m_bearingAccuracy=10;
 quality.gps(&msg);assert(quality.fastEvents==1&&!quality.m_firstDrivingCoursePending);
 fakeNow=100000000000;msg.fix.m_timestamp=100;
 r.loss(); r.drag(); r.gps(&msg); assert(r.fastEvents==2 && r.normalEvents==3);
 Renderer repaired; repaired.position.m_positionIsObsolete=true;
 repaired.position.m_lastRecenterObservationNanos=fakeNow-1000000000; repaired.gps(&msg);
 assert(repaired.fastEvents==1); // Silent subscription repair never emits LoseLocation.
 repaired.gps(&msg); assert(repaired.fastEvents==1 && repaired.normalEvents==1);
 Renderer wake; wake.position.m_lastRecenterObservationNanos=fakeNow-30000000000;
 wake.gps(&msg); assert(wake.fastEvents==1); // BOOTTIME age works without a rendered obsolete flag.
 Renderer fresh; fresh.position.m_lastRecenterObservationNanos=fakeNow-29999999999;
 fresh.gps(&msg); assert(fresh.fastEvents==0);
 Renderer browsing; browsing.position.m_positionIsObsolete=true; browsing.position.m_mode=location::NotFollow;
 browsing.gps(&msg); assert(browsing.fastEvents==0);
 Renderer zoom; zoom.position.m_positionIsObsolete=true; zoom.position.m_needBlockAutoZoom=true;
 zoom.gps(&msg); assert(zoom.fastEvents==0);
 Renderer future; future.position.m_lastRecenterObservationNanos=fakeNow+1;
 future.gps(&msg); assert(future.fastEvents==0);
 Renderer unknown; unknown.position.m_lastRecenterObservationNanos=0;
 unknown.gps(&msg); assert(unknown.fastEvents==0);
 Renderer ordinary; ordinary.position.m_isDrivingView=false; ordinary.position.m_positionIsObsolete=true;
 ordinary.gps(&msg); assert(ordinary.fastEvents==0);
 Renderer staleInput; staleInput.position.m_positionIsObsolete=true;
 staleInput.position.m_lastRecenterObservationNanos=1000000000;
 msg.fix.m_timestamp=89; staleInput.gps(&msg); assert(staleInput.fastEvents==0);
 Renderer outOfOrder; outOfOrder.position.m_positionIsObsolete=true;
 outOfOrder.position.m_lastRecenterObservationNanos=98000000000;
 msg.fix.m_timestamp=97; outOfOrder.gps(&msg); assert(outOfOrder.fastEvents==0);
 Renderer futureInput; futureInput.position.m_positionIsObsolete=true;
 msg.fix.m_timestamp=101; futureInput.gps(&msg); assert(futureInput.fastEvents==0);
 msg.fix.m_timestamp=100;
 Renderer route; route.position.routing=true; route.loss(); route.gps(&msg);
 assert(route.fastEvents==0 && route.normalEvents==1);
 Renderer disabled; disabled.m_cameraDrivingSession=false; disabled.loss(); disabled.gps(&msg);
 assert(disabled.fastEvents==0 && disabled.normalEvents==1);
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "RecoveredCamera.cpp"
            binary = Path(tmp) / "RecoveredCamera"
            source.write_text(harness)
            compiled = subprocess.run([compiler, "-std=c++20", "-DDEBUG", "-I", str(controls.ROOT / "libs"),
                                       str(source), "-o", str(binary)], capture_output=True, text=True)
            self.assertEqual(0, compiled.returncode, compiled.stderr)
            subprocess.run([str(binary)], check=True)

    def test_initial_driving_camera_caps_scale_without_changing_normal_autozoom(self):
        compiler = shutil.which("g++")
        if compiler is None:
            self.skipTest("C++ compiler unavailable: fast camera animation NOT_RUN")
        follow = controls.read("libs/drape_frontend/animation/follow_animation.cpp")
        normal_body = controls.method_body(follow, "void MapFollowAnimation::SetMaxDuration(double maxDuration)")
        fast_body = controls.method_body(follow, "void MapFollowAnimation::SetAcquisitionDuration(double maxDuration)")
        stream = controls.read("libs/drape_frontend/user_event_stream.cpp")
        self.assertIn("followEvent->IsFastAcquisition()", stream)
        self.assertIn("follow->SetAcquisitionDuration(driving_policy::kFastAcquisitionDurationSec)", stream)
        harness = r"""#include <algorithm>
#include <cassert>
struct Interpolator {
 bool active = true;
 double duration = 9.6;
 double minimum = 0;
 bool IsActive() const { return active; }
 void SetMaxDuration(double cap) { duration = std::min(duration, cap); }
 void SetMinDuration(double floor) { minimum = floor; duration = std::max(duration, floor); }
};
class MapFollowAnimation {
public:
 bool m_isAutoZoom = true;
 Interpolator m_angleInterpolator, m_scaleInterpolator, m_offsetInterpolator;
 void SetMaxDuration(double maxDuration) {""" + normal_body + r"""}
 void SetAcquisitionDuration(double maxDuration) {""" + fast_body + r"""}
};
int main() {
 MapFollowAnimation normal;
 normal.SetMaxDuration(1.5);
 assert(normal.m_scaleInterpolator.duration == 9.6);
 assert(normal.m_angleInterpolator.duration <= 1.5);
 MapFollowAnimation fast;
 fast.SetAcquisitionDuration(0.65);
 assert(fast.m_scaleInterpolator.duration <= 0.65);
 assert(fast.m_angleInterpolator.duration <= 0.65);
 assert(fast.m_offsetInterpolator.duration <= 0.65);
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "fast_camera.cpp"
            binary = Path(tmp) / "fast_camera"
            source.write_text(harness)
            compiled = subprocess.run([compiler, "-std=c++17", str(source), "-o", str(binary)],
                                      capture_output=True, text=True)
            self.assertEqual(0, compiled.returncode, compiled.stderr)
            subprocess.run([str(binary)], check=True)

    def test_camera_presentation_invalidates_scene_without_fresh_location(self):
        compiler = shutil.which("g++")
        if compiler is None:
            self.skipTest("C++ compiler unavailable: camera scene invalidation NOT_RUN")
        stream_source = controls.read("libs/drape_frontend/user_event_stream.cpp")
        body = controls.method_body(stream_source, "void UserEventStream::ApplyCameraPresentation(bool perspective)")
        discard = controls.method_body(stream_source, "void UserEventStream::DiscardPendingAutoPerspective()")
        harness = r"""#include <cassert>
#include <memory>
#include <list>
#include <mutex>
struct UserEvent {
 enum class EventType { AutoPerspective, ActiveFrame };
 virtual ~UserEvent() = default;
 virtual EventType GetType() const = 0;
};
struct ActiveFrameEvent : UserEvent {
 EventType GetType() const override { return EventType::ActiveFrame; }
};
struct SetAutoPerspectiveEvent : UserEvent {
 EventType GetType() const override { return EventType::AutoPerspective; }
};
template<typename T> using drape_ptr = std::unique_ptr<T>;
template<typename T> auto make_unique_dp() { return std::make_unique<T>(); }
struct ScreenBase { bool tilted=false; void SetAutoPerspective(bool) {}
 void ApplyPerspective(double angle,double,double) { assert(angle>0); tilted=true; }
 void ResetPerspective() { tilted=false; } double GetAngleFOV() const { return 1; } };
struct Navigator { ScreenBase screen; const ScreenBase & Screen() const { return screen; }
 void SetFromScreen(const ScreenBase & s) { screen=s; } };
struct Stream { Navigator m_navigator; int events=0; bool redraw=false;
 std::mutex m_lock;
 std::list<drape_ptr<UserEvent>> m_events;
 void ResetMapPlaneAnimations() {}
 void AddEvent(std::unique_ptr<ActiveFrameEvent> event) {
  ++events; m_events.push_back(std::move(event));
 }
 void queueStaleAuto() { m_events.push_back(std::make_unique<SetAutoPerspectiveEvent>()); }
 void DiscardPendingAutoPerspective() {""" + discard + r"""}
 void apply(bool perspective) {""" + body + r"""}
 void process() { redraw=events!=0; events=0; m_events.clear(); }
};
int main() {
 Stream s;
 s.queueStaleAuto();
 s.apply(true); assert(s.m_navigator.screen.tilted && s.events==1);
 assert(s.m_events.size()==1 && s.m_events.front()->GetType()==UserEvent::EventType::ActiveFrame);
 s.process(); assert(s.redraw); // No location/recenter event exists: presentation alone dirtied it.
 s.apply(false); assert(!s.m_navigator.screen.tilted && s.events==1);
 s.process(); assert(s.redraw); // Permission-disallow flatten is also rendered.
 s.process(); assert(!s.redraw); // No perpetual redraw loop.
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "camera_scene.cpp"
            binary = Path(tmp) / "camera_scene"
            source.write_text(harness)
            compiled = subprocess.run([compiler, "-std=c++17", str(source), "-o", str(binary)],
                                      capture_output=True, text=True)
            self.assertEqual(0, compiled.returncode, compiled.stderr)
            subprocess.run([str(binary)], check=True)

    def test_missing_or_reordered_detach_is_rejected(self):
        original_read = controls.read
        for replacement in ("", "toggle.setChecked(item.checked);"):
            def altered(path):
                source = original_read(path)
                if path.endswith("MenuAdapter.java"):
                    return source.replace("toggle.setOnCheckedChangeListener(null);", replacement)
                return source
            with self.subTest(replacement=replacement), patch.object(controls, "read", altered):
                with self.assertRaisesRegex(SystemExit, "detach the switch listener"):
                    controls.verify_track_recording()

    def test_incar_overlay_is_inspected(self):
        original = controls.by_id
        def missing_overlay(path, wanted):
            if "/src/inCar/" in path and wanted == "bottom_sheet_menu_item_switch":
                controls.fail("missing InCar switch")
            return original(path, wanted)
        with patch.object(controls, "by_id", missing_overlay):
            with self.assertRaisesRegex(SystemExit, "missing InCar switch"):
                controls.verify_track_recording()

    def test_production_position_age_includes_replay_and_sleep(self):
        compiler = shutil.which("g++")
        if compiler is None:
            self.skipTest("C++ compiler unavailable: native freshness NOT_RUN")
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "freshness.cpp"
            source.write_text('''#include "current_position_freshness.hpp"
#include <cassert>
int main() {
  assert(IsFreshPositionObservation(1000000000, 1000000000));
  assert(IsFreshPositionObservation(1000000000, 11000000000));
  assert(!IsFreshPositionObservation(1000000000, 11000000001));
  assert(!IsFreshPositionObservation(0, 1000000000));
  assert(!IsFreshPositionObservation(1000000001, 1000000000));
  assert(!IsFreshPositionObservation(1000000000, -1));
  assert(!IsFreshPositionObservation(1000000000, 301000000000));
}''')
            binary = Path(tmp) / "freshness"
            subprocess.run([compiler, "-std=c++17", "-I", str(ROOT / "libs/drape_frontend"),
                            str(source), "-o", str(binary)], check=True, capture_output=True)
            subprocess.run([str(binary)], check=True)

    def test_native_owner_preserves_modes_and_consumes_pending_once(self):
        compiler = shutil.which("g++")
        if not compiler:
            self.skipTest("C++ compiler unavailable: native recenter seam NOT_RUN")
        production = controls.read("libs/drape_frontend/my_position_controller.cpp")
        request = controls.method_body(production, "bool MyPositionController::RecenterPreservingMode()")
        apply = controls.method_body(production, "bool MyPositionController::TryRecenterPosition(int64_t now)")
        refresh = controls.method_body(production, "void MyPositionController::RefreshLocationFreshness(")
        gate = production[production.index("int64_t constexpr kRecenterWaitNanos"):
                          production.index("int const kPositionRoutingOffsetY")]
        harness = r'''#include "current_position_freshness.hpp"
#include <cassert>
#include <cmath>
#include <initializer_list>
''' + gate + r'''
int64_t now = 20'000'000'000;
int64_t PositionClockNanos() { return now; }
struct Point { int value; };
struct Listener {
  int calls = 0, centre = 0, published = 0;
  void PositionChanged(Point p, bool) { published = p.value; }
  void RecenterPosition(Point p) { ++calls; centre = p.value; }
};
struct GpsInfo { double m_timestamp; };
struct Timer { void Reset() {} };
void ResetNotification(int) {}
struct Owner {
  Listener listener;
  Listener * m_listener = &listener;
  int mode = 0;
  Point m_position{7}, m_lastHeldDrivingPosition{42};
  bool m_isPositionAssigned = true, m_positionIsObsolete = false, m_hasLastHeldDrivingPosition = false;
  bool m_isDirtyViewport = true, m_isDirtyAutoZoom = true, m_isPendingAnimation = true;
  int64_t m_lastRecenterObservationNanos = now, m_recenterDeadlineNanos = 0;
  double m_horizontalAccuracy = 5, m_lastLocationTimestamp = 0;
  Timer m_updateLocationTimer;
  void * m_animCreator = nullptr;
  int m_updateLocationNotifyId = 0;
  Point Position() const { return m_position; }
  bool IsModeHasPosition() const { return true; }
  bool request() {''' + request + r''' }
  bool TryRecenterPosition(int64_t now) {''' + apply + r''' }
  void refresh(GpsInfo const & info) {''' + refresh + r''' }
};
int main() {
  for (int mode : {0, 1, 2, 3, 4}) {
    Owner o;
    o.mode = mode;
    assert(o.request() && o.request());
    assert(o.listener.calls == 2 && o.listener.centre == 7 && o.mode == mode);
    assert(!o.m_isDirtyViewport && !o.m_isDirtyAutoZoom && !o.m_isPendingAnimation);
  }
  Owner o;
  o.m_lastRecenterObservationNanos = 1;
  o.m_hasLastHeldDrivingPosition = true;
  assert(!o.request() && o.listener.calls == 0 && o.listener.published == 0);
  auto const deadline = o.m_recenterDeadlineNanos;
  ++now;
  assert(o.request() && o.m_recenterDeadlineNanos == deadline);
  o.m_horizontalAccuracy = 500;
  o.refresh({20});
  assert(o.listener.calls == 0 && o.m_recenterDeadlineNanos == deadline);
  o.m_horizontalAccuracy = 50;
  o.refresh({20});
  o.refresh({20});
  assert(o.listener.calls == 1 && o.listener.centre == 42 && o.listener.published == 42);
  assert(o.m_recenterDeadlineNanos == 0);
  Owner late;
  late.m_isPositionAssigned = false;
  assert(!late.request());
  now = late.m_recenterDeadlineNanos;
  late.m_isPositionAssigned = true;
  late.refresh({50});
  assert(late.listener.calls == 0 && late.m_recenterDeadlineNanos == 0);
  assert(late.request() && late.listener.calls == 1);
  Owner future;
  future.m_lastRecenterObservationNanos = now + 1;
  assert(!future.request() && future.listener.calls == 0);
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "owner.cpp"
            source.write_text(harness)
            binary = Path(tmp) / "owner"
            result = subprocess.run([compiler, "-std=c++17", "-I", str(ROOT / "libs/drape_frontend"),
                                     str(source), "-o", str(binary)], capture_output=True, text=True)
            self.assertEqual(0, result.returncode, result.stderr)
            subprocess.run([str(binary)], check=True, timeout=10)

    def test_production_menu_command_guard(self):
        compiler, runtime = shutil.which("javac"), shutil.which("java")
        if not runtime:
            self.skipTest("Java unavailable: menu command guard NOT_RUN")
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "GuardTest.java"
            source.write_text('''import app.organicmaps.util.bottomsheet.MenuBottomSheetItem;
public class GuardTest {
 public static void main(String[] args) {
  for (boolean checked : new boolean[]{false, true}) {
   int[] calls = {0};
   MenuBottomSheetItem item = MenuBottomSheetItem.checkable(1, 2, checked, () -> calls[0]++);
   if (calls[0] != 0 || item.checked != checked) throw new AssertionError("binding dispatched");
   for (int gesture=0; gesture<100; gesture++)
     if (item.claimAction()) item.onClickListener.onClick();
   if (calls[0] != 1 || item.checked != checked) throw new AssertionError("double dispatch/optimistic state");
  }
  MenuBottomSheetItem ordinary = new MenuBottomSheetItem(1, 2, () -> {});
  if (!ordinary.claimAction() || !ordinary.claimAction()) throw new AssertionError("ordinary click changed");
 }
}''')
            production = ROOT / "android/app/src/main/java/app/organicmaps/util/bottomsheet/MenuBottomSheetItem.java"
            if compiler:
                compile_command = [compiler, "-d", tmp, str(production), str(source)]
            else:
                # This environment exposes jdk.compiler through java but no javac executable.
                probe = subprocess.run([runtime, "--list-modules"], capture_output=True, text=True)
                if "jdk.compiler@" not in probe.stdout:
                    self.skipTest("jdk.compiler unavailable: menu command guard NOT_RUN")
                bridge = Path(tmp) / "Compile.java"
                bridge.write_text("class Compile { public static void main(String[] a) { "
                                  "System.exit(javax.tools.ToolProvider.getSystemJavaCompiler().run(null, null, null, a)); }}")
                compile_command = [runtime, str(bridge), "-d", tmp, str(production), str(source)]
            subprocess.run(compile_command, check=True, capture_output=True)
            subprocess.run([runtime, "-cp", tmp, "GuardTest"], check=True)

    def test_native_mode_mutation_and_settings_handoff_regressions_are_rejected(self):
        original_read = controls.read
        cases = [
            ("my_position_controller.cpp", "  m_recenterDeadlineNanos = 0;", "  ChangeMode(location::Follow);\n  m_recenterDeadlineNanos = 0;", "must not change intent"),
            ("MwmActivity.java", "    mLocationActivityStopped = true;", "    mLocationActivityStopped = true;\n    mLocationPromptCoordinator.finishInCarRecenterRecovery();", "settings handoff"),
        ]
        for path, before, after, expected in cases:
            def altered(name):
                source = original_read(name)
                return source.replace(before, after) if name.endswith(path) else source
            with self.subTest(path=path), patch.object(controls, "read", altered):
                with self.assertRaisesRegex(SystemExit, expected):
                    controls.verify_my_position()

    def test_qualified_mobile_layout_selection_is_rejected(self):
        original_read = controls.read
        def altered(path):
            source = original_read(path)
            if path.endswith("MapButtonsController.java"):
                source = source.replace("layout = R.layout.in_car_map_buttons_layout_regular",
                                        "layout = R.layout.map_buttons_layout_regular")
            return source
        with patch.object(controls, "read", altered):
            with self.assertRaisesRegex(SystemExit, "dedicated regular layout"):
                controls.verify_track_recording()

    def test_persisting_recenter_recovery_is_rejected(self):
        original_read = controls.read
        def altered(path):
            source = original_read(path)
            if path.endswith("MwmActivity.java"):
                source = source.replace("    super.onRestoreInstanceState(savedInstanceState);",
                                        "    super.onRestoreInstanceState(savedInstanceState);\n"
                                        '    savedInstanceState.getBoolean("IN_CAR_RECENTER_RECOVERY", false);')
            return source
        with patch.object(controls, "read", altered):
            with self.assertRaisesRegex(SystemExit, "must not survive process recreation"):
                controls.verify_my_position()

    def test_qualified_incar_resource_cannot_restore_recording(self):
        original_root = controls.ROOT
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for mode in ("regular", "navigation"):
                relative = f"android/app/src/main/res/layout/in_car_map_buttons_layout_{mode}.xml"
                target = root / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text((original_root / relative).read_text())
            variant = root / "android/app/src/inCar/res/layout-land/in_car_map_buttons_layout_regular.xml"
            variant.parent.mkdir(parents=True)
            variant.write_text('<include layout="@layout/map_status_track_recording" />')
            with patch.object(controls, "ROOT", root), patch.object(controls, "read", lambda path: (original_root/path).read_text()):
                with self.assertRaisesRegex(SystemExit, "qualified/flavour variants"):
                    controls.verify_track_recording()

    def test_effective_incar_layouts_have_one_my_position_and_no_recording(self):
        import xml.etree.ElementTree as ET
        def ids(name, visiting=()):
            self.assertNotIn(name, visiting, "layout include cycle")
            choices = [ROOT / f"android/app/src/{flavour}/res/layout/{name}.xml" for flavour in ("inCar", "main")]
            path = next((p for p in choices if p.exists()), None)
            self.assertIsNotNone(path, name)
            result = []
            for element in ET.parse(path).getroot().iter():
                value = element.attrib.get(f"{{{controls.ANDROID_NS}}}id", "")
                if value:
                    result.append(value.split("/")[-1])
                include = element.attrib.get("layout", "")
                if element.tag == "include" and include.startswith("@layout/"):
                    result += ids(include.split("/")[-1], visiting + (name,))
            return result
        for mode in ("regular", "navigation"):
            actual = ids(f"in_car_map_buttons_layout_{mode}")
            self.assertEqual(1, actual.count("my_position"), actual)
            self.assertNotIn("track_recording_status", actual)

    def test_successful_native_dispatch_cannot_start_recovery(self):
        original_read = controls.read
        def altered(path):
            source = original_read(path)
            if path.endswith("LocationState.cpp"):
                source = source.replace("      if (dispatched)\n        return;", "      if (dispatched) {}")
            return source
        with patch.object(controls, "read", altered):
            with self.assertRaisesRegex(SystemExit, "gate Android recovery"):
                controls.verify_my_position()

    def test_application_recovery_rebinds_across_activity_gap(self):
        runtime = shutil.which("java")
        if not runtime:
            self.skipTest("Java unavailable: recovery delivery isolation NOT_RUN")
        probe = subprocess.run([runtime, "--list-modules"], capture_output=True, text=True)
        if "jdk.compiler@" not in probe.stdout:
            self.skipTest("jdk.compiler unavailable: recovery delivery isolation NOT_RUN")
        application = controls.read("android/app/src/main/java/app/organicmaps/MwmApplication.java")
        request = controls.method_body(application, "void requestInCarRecenterRecovery(long deadlineMs)")
        retry = controls.method_body(application, "private void retryPendingInCarRecenterRecovery()")
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "RelayTest.java"
            source.write_text('''class BuildConfig { static final boolean IS_IN_CAR=true; }
class SystemClock { static long now=1000; static long elapsedRealtime() { return now; } }
class MwmActivity { boolean ready; int deliveries; long deadline;
 boolean recoverInCarRecenterLocation(long deadlineMs) { deliveries++; deadline=deadlineMs; return ready; }
}
class Relay {
 long mPendingInCarRecenterRecoveryDeadlineMs; Object current;
 Object getTopActivity() { return current; }
 void requestInCarRecenterRecovery(long deadlineMs) {''' + request + ''' }
 void retryPendingInCarRecenterRecovery() {''' + retry + ''' }
}
public class RelayTest {
 public static void main(String[] args) {
  Relay app=new Relay(); app.requestInCarRecenterRecovery(31_000);
  if (app.mPendingInCarRecenterRecoveryDeadlineMs!=31_000) throw new AssertionError("lost between Activities");
  MwmActivity old=new MwmActivity(); app.current=old; app.retryPendingInCarRecenterRecovery();
  if (app.mPendingInCarRecenterRecoveryDeadlineMs!=31_000) throw new AssertionError("lost while stopped");
  app.current=new Object(); app.retryPendingInCarRecenterRecovery();
  if (app.mPendingInCarRecenterRecoveryDeadlineMs!=31_000) throw new AssertionError("stolen by another Activity");
  MwmActivity replacement=new MwmActivity(); replacement.ready=true; app.current=replacement;
  SystemClock.now=30_999;
  app.retryPendingInCarRecenterRecovery(); app.retryPendingInCarRecenterRecovery();
  if (app.mPendingInCarRecenterRecoveryDeadlineMs!=0 || replacement.deliveries!=1 || old.deliveries!=1
      || replacement.deadline!=31_000)
   throw new AssertionError("recovery not rebound with its original deadline and consumed once");
  app.current=null; app.requestInCarRecenterRecovery(60_999);
  app.current=replacement; SystemClock.now=60_999; app.retryPendingInCarRecenterRecovery();
  app.requestInCarRecenterRecovery(60_999);
  if (app.mPendingInCarRecenterRecoveryDeadlineMs!=0 || replacement.deliveries!=1)
   throw new AssertionError("expired Activity handoff or delayed renderer callback restarted recovery");
 }
}''')
            compiler = Path(tmp) / "Compile.java"
            compiler.write_text("class Compile { public static void main(String[] a) { "
                                "System.exit(javax.tools.ToolProvider.getSystemJavaCompiler().run(null, null, null, a)); }}")
            subprocess.run([runtime, str(compiler), "-d", tmp, str(source)], check=True, capture_output=True)
            subprocess.run([runtime, "-cp", tmp, "RelayTest"], check=True)

    def test_recording_switch_applies_requested_state(self):
        runtime = shutil.which("java")
        if not runtime:
            self.skipTest("Java unavailable: recording command isolation NOT_RUN")
        probe = subprocess.run([runtime, "--list-modules"], capture_output=True, text=True)
        if "jdk.compiler@" not in probe.stdout:
            self.skipTest("jdk.compiler unavailable: recording command isolation NOT_RUN")
        activity = controls.read("android/app/src/main/java/app/organicmaps/MwmActivity.java")
        command = controls.method_body(activity, "public void onTrackRecordingSwitchChanged(boolean enabled)")
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "RecordingTest.java"
            source.write_text('''class Map { static boolean engine=true; static boolean isEngineCreated() { return engine; } }
class TrackRecorder { static boolean enabled; static boolean nativeIsTrackRecordingEnabled() { return enabled; } }
class Activity {
 int starts, saves;
 void startTrackRecording() { starts++; TrackRecorder.enabled=true; }
 void onTrackRecordingSaved() { saves++; TrackRecorder.enabled=false; }
 void onTrackRecordingSwitchChanged(boolean enabled) {''' + command + ''' }
}
public class RecordingTest {
 public static void main(String[] args) {
  Activity a=new Activity();
  a.onTrackRecordingSwitchChanged(false);
  if (a.starts!=0 || a.saves!=0) throw new AssertionError("stale ON snapshot restarted stopped recorder");
  a.onTrackRecordingSwitchChanged(true); a.onTrackRecordingSwitchChanged(true);
  if (a.starts!=1 || !TrackRecorder.enabled) throw new AssertionError("start request not idempotent");
  a.onTrackRecordingSwitchChanged(false); a.onTrackRecordingSwitchChanged(false);
  if (a.saves!=1 || TrackRecorder.enabled) throw new AssertionError("stop request not idempotent");
  Map.engine=false; a.onTrackRecordingSwitchChanged(true);
  if (a.starts!=1) throw new AssertionError("started without engine");
 }
}''')
            compiler = Path(tmp) / "Compile.java"
            compiler.write_text("class Compile { public static void main(String[] a) { "
                                "System.exit(javax.tools.ToolProvider.getSystemJavaCompiler().run(null, null, null, a)); }}")
            subprocess.run([runtime, str(compiler), "-d", tmp, str(source)], check=True, capture_output=True)
            subprocess.run([runtime, "-cp", tmp, "RecordingTest"], check=True)

    def test_recording_forwarding_removal_is_rejected(self):
        original_read = controls.read
        def altered(path):
            source = original_read(path)
            if path.endswith("MenuBottomSheetFragment.java"):
                source = source.replace("activity.onTrackRecordingSwitchChanged(enabled);", "")
            return source
        with patch.object(controls, "read", altered):
            with self.assertRaisesRegex(SystemExit, "still reach the Activity"):
                controls.verify_track_recording()

class PostMergeAuditRegressionTests(unittest.TestCase):
    """Source contracts complement, but do not replace, Android/TS18 runtime tests."""

    def test_repeated_flat_perspective_sync_avoids_restarting_renderer(self):
        renderer = controls.read("libs/drape_frontend/frontend_renderer.cpp")
        body = renderer.split("void FrontendRenderer::ApplyPerspectivePermission(bool allowed)", 1)[1]
        body = body.split("bool FrontendRenderer::ToggleCameraViewAndRecenter()", 1)[0]
        self.assertIn("bool const hadManualOverride = m_manualCameraPresentation;", body)
        self.assertRegex(body, r"if \(changed \|\| hadManualOverride \|\| "
                         r"m_userEventStream\.GetCurrentScreen\(\)\.isPerspective\(\)\s*\|\|\s*"
                         r"m_userEventStream\.GetCurrentScreen\(\)\.isAutoPerspective\(\)\)")
        self.assertIn("m_userEventStream.ApplyCameraPresentation(false);", body)
        self.assertIn("m_userEventStream.DiscardPendingAutoPerspective();", body)
        queue = controls.read("libs/drape_frontend/user_event_stream.cpp")
        self.assertIn("void UserEventStream::DiscardPendingAutoPerspective()", queue)
        self.assertIn("m_events.remove_if", queue)

    def test_place_page_redraw_cache_is_incar_only(self):
        source = controls.read("android/app/src/main/java/app/organicmaps/widget/placepage/PlacePageButtons.java")
        self.assertIn("if (BuildConfig.IS_IN_CAR && buttons.equals(mRenderedButtons)", source)
        self.assertIn("selectionGeneration == mRenderedSelectionGeneration", source)
        self.assertIn("restoreAvailable == mRenderedRestoreAvailable", source)
        self.assertIn("nativeHasRecentlyDeletedBookmark()", source)
        factory = controls.read("android/app/src/main/java/app/organicmaps/widget/placepage/PlacePageButtonFactory.java")
        self.assertIn("nativeHasRecentlyDeletedBookmark() ? R.string.restore : R.string.save", factory)

    def test_countdown_text_is_resource_format_driven(self):
        from xml.etree import ElementTree
        resources = ElementTree.fromstring(
            controls.read("android/app/src/main/res/values/in_car_control_preferences.xml"))
        strings = {item.attrib["name"]: item.text for item in resources.findall("string")}
        self.assertEqual("%1$d%2$s", strings["in_car_navigation_countdown_seconds"])
        for locale in ("ar", "fr", "in", "ja"):
            translated = ElementTree.fromstring(controls.read(
                f"android/app/src/main/res/values-{locale}/strings.xml"))
            self.assertTrue(translated.find("string[@name=\"second\"]").text)
        self.assertEqual("%1$s · %2$d", strings["in_car_navigation_start_countdown"])
        place_page = controls.read("android/app/src/main/java/app/organicmaps/widget/placepage/PlacePageButtons.java")
        start = controls.read("android/app/src/main/java/app/organicmaps/routing/RoutingBottomMenuController.java")
        self.assertIn("getString(R.string.in_car_navigation_countdown_seconds, seconds, getString(R.string.second))", place_page)
        self.assertIn("mContext.getString(R.string.in_car_navigation_start_countdown,", start)

class InCarNativeCameraProductionProbeTests(unittest.TestCase):
    """Compile the actual C++ production method against minimal seam fakes."""

    def test_repeated_permission_messages_avoid_resets_and_discard_stale_events(self):
        compiler = shutil.which("c++") or shutil.which("g++")
        if not compiler:
            self.skipTest("C++ compiler unavailable: native renderer probe NOT_RUN")
        renderer = controls.read("libs/drape_frontend/frontend_renderer.cpp")
        method = renderer.split("void FrontendRenderer::ApplyPerspectivePermission(bool allowed)", 1)[1]
        method = "void FrontendRenderer::ApplyPerspectivePermission(bool allowed)" + (
            method.split("bool FrontendRenderer::ToggleCameraViewAndRecenter()", 1)[0])
        fixture = r"""
#include <cassert>
#include <memory>
#include <utility>

struct SetAutoPerspectiveEvent { explicit SetAutoPerspectiveEvent(bool) {} };
template <typename T, typename... A>
std::unique_ptr<T> make_unique_dp(A&&... a) {
  return std::make_unique<T>(std::forward<A>(a)...);
}
struct PositionController {
  bool routing = true;
  int updates = 0;
  bool IsInRouting() const { return routing; }
  void EnablePerspectiveInRouting(bool) { ++updates; }
};
struct Screen {
  bool perspective = false;
  bool autoPerspective = false;
  bool isPerspective() const { return perspective; }
  bool isAutoPerspective() const { return autoPerspective; }
};
struct UserEvents {
  Screen screen;
  int applied = 0;
  int purged = 0;
  Screen const & GetCurrentScreen() const { return screen; }
  void DiscardPendingAutoPerspective() { ++purged; }
  void ApplyCameraPresentation(bool perspective) {
    DiscardPendingAutoPerspective();
    ++applied; screen.perspective = perspective; screen.autoPerspective = false;
  }
};
struct FrontendRenderer {
  bool m_enablePerspectiveInNavigation = false;
  bool m_manualCameraPresentation = false;
  PositionController position;
  PositionController * m_myPositionController = &position;
  UserEvents m_userEventStream;
  int queued = 0;
  void AddUserEvent(std::unique_ptr<SetAutoPerspectiveEvent>) { ++queued; }
  void ApplyPerspectivePermission(bool allowed);
};
""" + method + r"""
int main() {
  FrontendRenderer renderer;
  renderer.ApplyPerspectivePermission(false);
  renderer.ApplyPerspectivePermission(false);
  assert(renderer.m_userEventStream.applied == 0);
  assert(renderer.m_userEventStream.purged == 2);
  assert(renderer.position.updates == 0);
  renderer.m_userEventStream.screen.perspective = true;
  renderer.ApplyPerspectivePermission(false);
  assert(renderer.m_userEventStream.applied == 1);
  assert(renderer.m_userEventStream.purged == 3);
  assert(!renderer.m_userEventStream.screen.perspective);
  renderer.ApplyPerspectivePermission(false);
  assert(renderer.m_userEventStream.applied == 1);
  assert(renderer.m_userEventStream.purged == 4);
  renderer.m_userEventStream.screen.autoPerspective = true;
  renderer.ApplyPerspectivePermission(false);
  assert(renderer.m_userEventStream.applied == 2);
  assert(!renderer.m_userEventStream.screen.autoPerspective);
  renderer.m_manualCameraPresentation = true;
  renderer.ApplyPerspectivePermission(false);
  assert(!renderer.m_manualCameraPresentation);
  assert(renderer.m_userEventStream.applied == 3);
  renderer.m_enablePerspectiveInNavigation = true;
  renderer.ApplyPerspectivePermission(false);
  assert(renderer.position.updates == 1);
  assert(renderer.m_userEventStream.applied == 4);
  renderer.ApplyPerspectivePermission(false);
  assert(renderer.m_userEventStream.applied == 4);
  renderer.ApplyPerspectivePermission(true);
  assert(renderer.position.updates == 2);
  assert(renderer.queued == 1);
  renderer.ApplyPerspectivePermission(true);
  assert(renderer.queued == 1);
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "probe.cpp"
            executable = Path(tmp) / "probe"
            source.write_text(fixture)
            subprocess.run([compiler, "-std=c++17", "-Wall", "-Wextra", "-Werror",
                            str(source), "-o", str(executable)], check=True, capture_output=True, text=True)
            subprocess.run([str(executable)], check=True, capture_output=True, text=True)

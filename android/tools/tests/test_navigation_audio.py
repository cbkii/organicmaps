"""Host probes for InCar playback. They do not establish speaker output."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SOUND = ROOT / 'sdk/src/main/java/app/organicmaps/sdk/sound'


def run_probe(files, main):
    with tempfile.TemporaryDirectory() as work:
        sources = []
        for path, text in files.items():
            path = Path(work) / path
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
            sources.append(str(path))
        subprocess.run(['java', '-m', 'jdk.compiler/com.sun.tools.javac.Main', '--release', '17',
                        '-d', work, *sources], check=True, timeout=30)
        subprocess.run(['java', '-cp', work, main], check=True, timeout=10)


class NavigationAudioTest(unittest.TestCase):
    def test_accepted_in_car_start_enables_speech_once_before_presentation(self):
        controller = (SOUND.parent / 'routing/RoutingController.java').read_text()
        gate = controller[controller.index('  static final class RouteStartGate'):controller.index('  private static final RoutingController sInstance')]
        start = controller[controller.index('  public long getRouteRevision()'):controller.index('  public void replaceStop(')]
        run_probe({'Start.java': '''
public class Start {
  static final String TAG = "test";
  static class Logger {static void d(String a,String b){} static void w(String a,String b){}}
  static class Config {static boolean car = true; static boolean isInCar(){return car;}}
  static class TtsPlayer {
    static boolean enabled; static int requests;
    static void setEnabled(boolean on){enabled=on; requests++;}
  }
  static class Framework {
    static void nativeRouteRemoveElevationActivePoint(){}
    static void nativeFollowRoute(){}
  }
  enum State { NAVIGATION }
  boolean planning=true, built=true;
  boolean isPlanning(){return planning;}
  boolean isBuilt(){return built;}
  void saveRoute(){}
  void setState(State state){planning=false;}
  void cancelPlanning(boolean fire){}
  int starts;
  void startNavigation(){
    if(Config.car && !TtsPlayer.enabled)throw new AssertionError("new route started muted");
    starts++;
  }
  final RouteStartGate mRouteStartGate=new RouteStartGate();
''' + gate + start + '''
  public static void main(String[] args){
    Start route=new Start();
    long old=route.getRouteRevision();
    route.mRouteStartGate.invalidate();
    route.startIfRouteRevisionMatches(old);
    route.built=false; route.start();
    if(TtsPlayer.requests!=0 || route.starts!=0)throw new AssertionError("stale START");
    route.built=true; route.start();
    TtsPlayer.enabled=false; // Operator mutes this route.
    route.start();
    if(TtsPlayer.enabled || TtsPlayer.requests!=1 || route.starts!=1)throw new AssertionError("duplicate START");
    route.planning=true; route.mRouteStartGate.invalidate();
    route.startIfRouteRevisionMatches(route.getRouteRevision());
    if(TtsPlayer.requests!=2 || route.starts!=2)throw new AssertionError("accepted disclaimer");
    Config.car=false; TtsPlayer.enabled=false; route.planning=true; route.start();
    if(TtsPlayer.enabled || TtsPlayer.requests!=2)throw new AssertionError("non-car preference");
  }
}
'''}, 'Start')

    def test_offline_pack_never_holds_the_admission_lock_during_extraction(self):
        source = (SOUND / 'OfflineNavigationVoicePack.java').read_text()
        fields = source[source.index('  private static final String PACK_ASSET_PATH'):source.index('  public enum Mode')]
        cache = source[source.index('  public static void prepareForNavigation'):source.index('  private static SharedPreferences preferences')]
        cleanup = source[source.index('  private static void deleteRecursively'):]
        run_probe({'Cache.java': '''
import java.util.*;
import java.io.*;
import java.util.zip.*;
import java.security.*;
public class Cache {
  @interface Nullable {}
  @interface NonNull {}
  static String TAG="";
  static class Logger {static void w(Object... args){}}
  enum Mode { VOICE, OFF, TONE_ALL, TONE_ALERTS }
  static class Config {static boolean car=false;static boolean isInCar(){return car;}}
  static Mode mode=Mode.VOICE;
  static Mode getMode(Context c){return mode;}
  static class ThreadPool {
    static Runnable pending;
    static java.util.concurrent.Executor getStorage(){
      return r->{if(pending!=null)throw new AssertionError("duplicate worker");pending=r;};
    }
  }
  static class Context {
    final File dir=new File(System.getProperty("java.class.path"),"test-cache");
    boolean storage;
    Context getApplicationContext(){return this;}
    File getCacheDir(){if(!storage)throw new AssertionError("inline I/O");return dir;}
    Context getAssets(){return this;}
    InputStream open(String path)throws IOException {
      if(Thread.holdsLock(EXTRACTION_LOCK))throw new AssertionError("storage blocks GPS");
      if(cacheDirectoryAsync(this)!=null)throw new AssertionError("partial cache");
      return new FileInputStream(new File("''' + (ROOT / 'app/src/inCar/assets').as_posix() + '''",path));
    }
  }
  public static void main(String[] args){
    Context c=new Context();
    prepareForNavigation(c);
    Config.car=true;
    for(Mode m:Mode.values())if(m!=Mode.VOICE){mode=m;prepareForNavigation(c);}
    if(ThreadPool.pending!=null)throw new AssertionError("unselected preload");
    mode=Mode.VOICE;
    prepareForNavigation(c);
    if(ThreadPool.pending==null)throw new AssertionError("no preload");
    if(cacheDirectoryAsync(c)!=null||cacheDirectoryAsync(c)!=null)throw new AssertionError();
    c.storage=true;
    ThreadPool.pending.run();
    c.storage=false;
    File ready=cacheDirectoryAsync(c);
    if(ready==null||!isCompleteCache(ready))throw new AssertionError("incomplete warm cache");
  }
''' + fields + cache + cleanup}, 'Cache')

    def test_focus_to_first_word_and_queue_accounting(self):
        source = (SOUND / 'TtsPlayer.java').read_text()
        completion = source[source.index('  private enum Completion'):source.index('  // Invalidates callbacks')]
        stop = source[source.index('  private void handleStop('):source.index('  private boolean mInitializing;')]
        preview = source[source.index('  public enum TestResult'):source.index('  private void postSpeechFailure(')]
        start = source.index('  private boolean speakSequence(')
        end = source.index('  public void stop()', start)
        run_probe({'Speech.java': '''
import java.util.concurrent.atomic.AtomicInteger;
import java.util.*;
import java.util.function.Consumer;
public class Speech {
  @interface MainThread {}
  static class UiThread {
    static Runnable timer;
    static List<Runnable> posts=new ArrayList<>();
    static void runLater(Runnable r,long delay){
      if(timer!=null||delay!=10000)throw new AssertionError("deadline");
      timer=r;
    }
    static void runLater(Runnable r){posts.add(r);}
    static void cancelDelayedTasks(Runnable r){if(r==timer)timer=null;}
    static void flush(){for(Runnable r:posts)r.run();posts.clear();}
  }
  static class ThreadPool {
    static Runnable work;
    static java.util.concurrent.Executor getWorker(){
      return r->{if(work!=null)throw new AssertionError("duplicate probe");work=r;};
    }
    static void drain(){var r=work;work=null;r.run();}
  }
  boolean isEnabled(){return Config.TTS.isEnabled();}
  @interface NonNull {}
  @interface Nullable {}
  static class SystemClock {static long elapsedRealtime(){return 100;}}
  Runnable mSpeechFailure;
  long mSpeechStartMs;
  boolean focus;
  void releaseAudioFocusSafely(){focus=false;}
  void postSpeechFailure(Runnable f,int generation,long start){f.run();}
  void stop(){
    clearPlaybackCheckLocked();mUtteranceGeneration.incrementAndGet();
    mPendingUtterances.clear();releaseAudioFocusSafely();
  }
  static class Config {
    static boolean car=true;
    static boolean isInCar(){return car;}
    static class TTS { static boolean isEnabled(){ return true; } }
  }
  static class Logger {static void w(Object...args){} static void d(Object...args){} static void i(Object...args){}}
  class AudioFocusManager {
    boolean granted=true;
    int queries;
    boolean requestAudioFocus(){focus=granted;return granted;}
    boolean music; boolean isMusicActive(){queries++;return music;}
  }
  class TextToSpeech {
    static final int QUEUE_FLUSH=0, QUEUE_ADD=1, SUCCESS=0, ERROR=-1;
    List<String> calls=new ArrayList<>();
    boolean refuseNext, reject, busy, throwNext;
    Completion terminal;
    Runnable during;
    int probes;
    boolean disconnected;
    boolean isSpeaking(){probes++;if(disconnected)throw new IllegalStateException();return busy;}
    int speak(String text,int mode,Object params,String id){
      if(!id.matches("[0-9]+:[0-9]+"))throw new AssertionError("prompt leaked in id");
      if(reject){handleStop(id,terminal==null?Completion.ERROR:terminal);return -1;}
      calls.add(text+mode);
      if(during!=null){var r=during;during=null;r.run();}
      if(throwNext&&mode==QUEUE_ADD)throw new IllegalStateException();
      return refuseNext&&mode==QUEUE_ADD?-1:SUCCESS;
    }
    boolean rejectSilent;
    int playSilentUtterance(long duration,int mode,String id){
      if(duration!=(Config.car?150:50))throw new AssertionError("lead time");
      calls.add("silent"+mode);return rejectSilent?ERROR:SUCCESS;
    }
  }
  String makeUtteranceId(int gen,String id){return gen+":"+id;}
  void releaseAudioFocusIfCurrent(int gen){}
  void failClosedForEngine(int gen,String message,Throwable e,Integer queue){throw new AssertionError(e);}
  String TAG="",TTS_SILENT_UTTERANCE_ID="silent";
  Object mPlaybackLock=new Object(),mParams=new Object();
  int mInitGeneration,TTS_SPEAK_DELAY_MILLIS=50;
  AtomicInteger mUtteranceGeneration=new AtomicInteger();
  List<String> mPendingUtterances=new ArrayList<>();
  TextToSpeech mTts=new TextToSpeech();
  AudioFocusManager mAudioFocusManager=new AudioFocusManager();
''' + completion + stop + preview + source[start:end] + '''
  public static void main(String[] args){
    Speech p=new Speech();
    String[] words={"first","next"};
    if(!p.speakSequence(words,null)||!p.mTts.calls.equals(List.of("first0","next1"))
        ||p.mPendingUtterances.size()!=2||p.mAudioFocusManager.queries!=1)
      throw new AssertionError("InCar delayed first speech: "+p.mTts.calls);
    p.mAudioFocusManager.music=true;
    for(boolean reject:new boolean[]{false,true}){
      p.mTts.calls.clear();p.mTts.rejectSilent=reject;
      if(!p.speakSequence(words,null)||!p.mTts.calls.equals(List.of("silent0",reject?"first0":"first1","next1"))
          ||p.mPendingUtterances.size()!=2)throw new AssertionError("lead or speech queue");
      for(String id:List.copyOf(p.mPendingUtterances))p.handleStop(id,Completion.DONE);
      if(p.focus)throw new AssertionError("missing silence callback held focus");
    }
    p.mAudioFocusManager.music=false;p.mTts.rejectSilent=false;
    p.mTts.calls.clear();p.mAudioFocusManager.granted=false;
    if(p.speakSequence(words,null)||!p.mTts.calls.isEmpty()||p.mPendingUtterances.size()!=0)
      throw new AssertionError("focus denial did not stop speech");
    p.mAudioFocusManager.granted=true;p.mTts.refuseNext=true;
    int[] tones={0};
    for(boolean throwing:new boolean[]{false,true})for(Completion terminal:Completion.values()){
      p.mTts.throwNext=throwing;
      int before=tones[0];
      p.mTts.calls.clear();
      if(!p.speakSequence(new String[]{"first","next","last"},()->tones[0]++)
          ||!p.mTts.calls.equals(List.of("first0","next1"))||!p.focus
          ||p.mPendingUtterances.size()!=1||tones[0]!=before)
        throw new AssertionError("rejected follow-up cancelled the accepted turn");
      String gen=p.mUtteranceGeneration.get()+":";
      p.handleStop(gen+"1",Completion.ERROR);
      if(!p.focus)throw new AssertionError("late rejection callback released focus");
      p.handleStop(gen+"0",terminal);
      if(p.focus||tones[0]!=before+(terminal==Completion.ERROR?1:0))
        throw new AssertionError("completion after partial rejection "+terminal);
    }
    p.mTts.throwNext=false;p.mTts.refuseNext=false;
    for(boolean replace:new boolean[]{true,false}){
      p.mTts.calls.clear();
      p.mTts.during=()->{
        if(replace)p.speakSequence(new String[]{"replacement"},null);
        else p.stop();
      };
      p.speakSequence(words,null);
      if(!p.mTts.calls.equals(replace?List.of("first0","replacement0"):List.of("first0"))||p.focus!=replace)
        throw new AssertionError("queued a stale follow-up after interruption: "+p.mTts.calls);
      p.stop();
    }
    p.mTts.reject=true;
    for(String[] prompt:List.of(new String[]{"turn"},words))for(Completion end:Completion.values()){
      int before=tones[0];
      p.mTts.terminal=end;
      p.speakSequence(prompt,()->tones[0]++);
      if(tones[0]!=before+(end==Completion.ERROR?1:0)||p.focus||UiThread.timer!=null
          ||!p.mPendingUtterances.isEmpty())throw new AssertionError("reply overrode "+end);
    }
    p.mTts.reject=false;p.mTts.terminal=null;
    List<TestResult> results=new ArrayList<>();
    Consumer<TestResult> report=results::add;
    p.testVoice("sample",report);
    Runnable timer=UiThread.timer;
    String sample=p.mPendingUtterances.get(0);
    if(!p.focus||!results.isEmpty())throw new AssertionError("reported before completion");
    timer.run();p.handleStop(sample,Completion.DONE);UiThread.flush();
    if(p.focus||UiThread.timer!=null||!results.equals(List.of(TestResult.TIMEOUT)))
      throw new AssertionError("missing terminal callback");
    p.testVoice("sample",report);
    p.handleStop(p.mPendingUtterances.get(0),Completion.DONE);UiThread.flush();
    p.mAudioFocusManager.granted=false;p.testVoice("sample",report);UiThread.flush();
    p.mAudioFocusManager.granted=true;p.mTts.reject=true;p.testVoice("sample",report);UiThread.flush();
    if(p.focus||UiThread.timer!=null||
        !results.equals(List.of(TestResult.TIMEOUT,TestResult.DONE,TestResult.NO_FOCUS,TestResult.FAILED)))
      throw new AssertionError("wrong or duplicate result "+results);
    p.mTts.reject=false;p.testVoice("sample",report);timer=UiThread.timer;
    p.speakSequence(new String[]{"route"},null);
    Runnable routeCheck=UiThread.timer;
    timer.run();p.cancelVoiceTest(report);
    p.testVoice("sample",report);UiThread.flush();
    if(!p.focus||UiThread.timer!=routeCheck||results.size()!=5||results.get(4)!=TestResult.BUSY
        ||!p.mTts.calls.get(p.mTts.calls.size()-1).equals("route0"))
      throw new AssertionError("preview displaced route");
    if(routeCheck==null)throw new AssertionError("no idle check");
    routeCheck.run();
    if(p.mTts.probes!=0)throw new AssertionError("binder query on UI thread");
    ThreadPool.drain();UiThread.flush();
    if(p.focus||UiThread.timer!=null||!p.mPendingUtterances.isEmpty())
      throw new AssertionError("lost callback ducked music after engine went idle");
    p.mTts.busy=true;
    p.speakSequence(new String[]{"long turn"},null);
    Runnable check=UiThread.timer;UiThread.timer=null;check.run();ThreadPool.drain();UiThread.flush();
    if(!p.focus||p.mPendingUtterances.size()!=1||UiThread.timer==null)throw new AssertionError("long turn cut off");
    p.mTts.busy=false;
    UiThread.timer.run();ThreadPool.drain();UiThread.flush();
    if(p.focus)throw new AssertionError("idle long direction held focus");
    p.speakSequence(new String[]{"new turn"},null);
    UiThread.timer.run();ThreadPool.drain();
    p.speakSequence(new String[]{"replacement"},null);UiThread.flush();
    if(!p.focus||p.mPendingUtterances.size()!=1)throw new AssertionError("old check released replacement");
    Runnable retired=UiThread.timer;int previousProbes=p.mTts.probes;
    p.handleStop(p.mPendingUtterances.get(0),Completion.DONE);
    retired.run();ThreadPool.drain();
    if(p.focus||UiThread.timer!=null||p.mTts.probes!=previousProbes)throw new AssertionError("stale check");
    p.mTts.disconnected=true;
    p.speakSequence(new String[]{"lost"},()->{throw new AssertionError("late tone");});
    UiThread.timer.run();ThreadPool.drain();UiThread.flush();
    if(p.focus||UiThread.timer!=null||!p.mPendingUtterances.isEmpty())
      throw new AssertionError("broken speech connection retained focus");
    p.mTts.disconnected=false;
    p.speakSequence(new String[]{"arrived"},()->{throw new AssertionError("old service callback");});
    p.finishArrival();
    if(!p.focus||p.mSpeechFailure!=null)throw new AssertionError("interrupted arrival or retained service");
    p.handleStop(p.mPendingUtterances.get(0),Completion.DONE);
    if(p.focus||UiThread.timer!=null)throw new AssertionError("arrival retained focus");
    p.speakSequence(new String[]{"arrived"},null);
    p.finishArrival();p.cancelArrival();
    if(p.focus||UiThread.timer!=null)throw new AssertionError("arrival persisted into next route");
    p.speakSequence(new String[]{"arrived"},null);
    p.finishArrival();
    Runnable orphan=UiThread.timer;
    orphan.run();
    if(p.focus||UiThread.timer!=null)throw new AssertionError("unresponsive arrival held focus");
    p.speakSequence(new String[]{"arrived"},null);
    p.finishArrival();
    p.speakSequence(new String[]{"new direction"},null);
    orphan.run();p.cancelArrival();
    if(!p.focus)throw new AssertionError("new route interrupted");
    p.stop();
    p.mTts.calls.clear();p.mTts.refuseNext=false;Config.car=false;p.mAudioFocusManager.music=true;
    if(!p.speakSequence(words,null)||!p.mTts.calls.equals(List.of("silent0","first1","next1"))
        ||p.mPendingUtterances.size()!=3)throw new AssertionError("non-InCar changed");
  }
}
'''}, 'Speech')

    def test_guidance_signals_are_scoped_replaceable_and_bounded(self):
        pkg = 'app/organicmaps/sdk/sound/'
        run_probe({
            pkg+'GuidancePriority.java': (SOUND/'GuidancePriority.java').read_text(),
            'androidx/annotation/NonNull.java': 'package androidx.annotation;public @interface NonNull{}',
            'android/os/SystemClock.java': '''package android.os;
              public class SystemClock {
                public static long now=1;
                public static long elapsedRealtime(){return now;}
                public static long elapsedRealtimeNanos(){return now*1000000;}
              }''',
            'android/content/Context.java': '''package android.content;
              public class Context {
                public Context getApplicationContext(){return this;}
                public String log="";
                public boolean fail;
                public void sendBroadcast(Intent i){
                  if(fail)throw new SecurityException();
                  if(i.stamp!=android.os.SystemClock.elapsedRealtimeNanos())throw new AssertionError();
                  log+=i.channel+":"+i.active+" ";
                }
              }''',
            'android/content/Intent.java': '''package android.content;
              public class Intent {
                public static final int FLAG_RECEIVER_REGISTERED_ONLY=1,FLAG_RECEIVER_FOREGROUND=2;
                long channel=-1,active=-1,stamp;
                public Intent(String a){if(!a.equals("app.organicmaps.incar.GUIDANCE_V1"))throw new AssertionError();}
                public Intent setPackage(String p){if(!p.equals("com.tw.media"))throw new AssertionError();return this;}
                public Intent addFlags(int f){if(f!=3)throw new AssertionError();return this;}
                public Intent putExtra(String k,long v){
                  switch(k){
                    case "channel":channel=v;break;
                    case "active":active=v;break;
                    case "stamp":stamp=v;break;
                    default:throw new AssertionError();
                  }
                  return this;
                }
              }''',
            'app/organicmaps/sdk/util/log/Logger.java': '''package app.organicmaps.sdk.util.log;
              public class Logger {public static void w(Object...args){} public static void i(Object...args){}}''',
            'app/organicmaps/sdk/util/concurrency/UiThread.java': '''package app.organicmaps.sdk.util.concurrency;
              public class UiThread {
                public static final java.util.Set<Runnable> tasks=new java.util.HashSet<>();
                public static void runLater(Runnable r,long ms){
                  if(ms!=1000||!tasks.add(r))throw new AssertionError();
                }
                public static void cancelDelayedTasks(Runnable r){tasks.remove(r);}
              }''',
            pkg+'Signal.java': '''package app.organicmaps.sdk.sound;
              import static app.organicmaps.sdk.util.concurrency.UiThread.tasks;
              public class Signal {
                public static void main(String[] args){
                  var c=new android.content.Context();
                  var a=new GuidancePriority(c,false);
                  var b=new GuidancePriority(c,false);
                  var cue=new GuidancePriority(c,true);
                  a.start();cue.start();b.start();a.stop();a.run();
                  if(tasks.size()!=2)throw new AssertionError();
                  android.os.SystemClock.now+=1000;tasks.remove(b);b.run();
                  cue.stop();cue.stop();android.os.SystemClock.now+=45000;b.run();
                  if(!tasks.isEmpty()||!c.log.equals("0:1 1:1 0:1 0:1 1:0 0:0 "))throw new AssertionError(c.log);
                  c.fail=true;a.start();a.stop();
                  if(!tasks.isEmpty())throw new AssertionError("signal failure retained callback");
                }
              }'''
        }, 'app.organicmaps.sdk.sound.Signal')

    def test_offline_cues_share_focus_until_completion_or_loss(self):
        pkg = 'app/organicmaps/sdk/sound/'
        run_probe({
            'app/organicmaps/sdk/util/concurrency/UiThread.java': '''package app.organicmaps.sdk.util.concurrency;
              public class UiThread {
                public static Runnable guard,lead;
                public static void runLater(Runnable r,long ms){if(ms==150){lead=r;return;}if(guard!=null||ms!=10000)throw new AssertionError();guard=r;}
                public static void cancelDelayedTasks(Runnable r){if(guard==r)guard=null;}
              }''',
            pkg+'MediaPlayerWrapper.java': (SOUND/'MediaPlayerWrapper.java').read_text(),
            'androidx/annotation/NonNull.java': 'package androidx.annotation;public @interface NonNull{}',
            'androidx/annotation/Nullable.java': 'package androidx.annotation;public @interface Nullable{}',
            'androidx/annotation/RawRes.java': 'package androidx.annotation;public @interface RawRes{}',
            'android/os/Build.java': '''package android.os; public class Build {
              public static class VERSION {public static int SDK_INT=29;} }''',
            'android/content/Context.java': '''package android.content;public class Context {
              public Context createAttributionContext(String name){return this;}
              public Context getResources(){return this;}
              public android.content.res.AssetFileDescriptor openRawResourceFd(int id){
                return new android.content.res.AssetFileDescriptor();}
            }''',
            'android/content/res/AssetFileDescriptor.java': '''package android.content.res;
              public class AssetFileDescriptor implements java.io.Closeable {
                public Object getFileDescriptor(){return this;}public long getStartOffset(){return 0;}
                public long getLength(){return 1;}public void close()throws java.io.IOException{}
              }''',
            'app/organicmaps/sdk/util/Config.java': '''package app.organicmaps.sdk.util;public class Config {
              public static boolean isInCar(){return true;}
              public static class TTS {public static float getVolume(){return 0.7f;}}
            }''',
            'app/organicmaps/sdk/util/log/Logger.java': '''package app.organicmaps.sdk.util.log;
              public class Logger {public static void w(Object...args){} public static void i(Object...args){}}''',
            'android/media/MediaPlayer.java': '''package android.media;
              import java.util.function.Consumer;
              public class MediaPlayer {
                public static MediaPlayer instance;
                public MediaPlayer(){instance=this;}
                public int starts,levels;public boolean fail,playing;
                public interface Error {boolean onError(MediaPlayer p,int a,int b);}
                public Consumer<MediaPlayer> ready,done;public Error error;
                public void setAudioAttributes(Object args){}
                public void setVolume(float l,float r){levels++;if(l!=0.7f||r!=l)throw new AssertionError("gain");}
                public void setOnPreparedListener(Consumer<MediaPlayer> f){ready=f;}
                public void setOnCompletionListener(Consumer<MediaPlayer> f){done=f;}
                public void setOnErrorListener(Error f){error=f;}
                public void setDataSource(Object...args)throws java.io.IOException{}
                public int closes;
                public void prepareAsync(){}public void release(){closes++;}public void reset(){playing=false;}
                public boolean isPlaying(){return playing;}public void stop(){playing=false;}
                public void start(){if(fail)throw new IllegalStateException();starts++;playing=true;}
              }''',
            pkg+'Probe.java': '''package app.organicmaps.sdk.sound;
              import java.util.List;
              import java.io.File;
              class AudioFocusManager {
                static Object AUDIO_ATTRIBUTES=new Object();
                static Runnable loss;static boolean grant=true;static int requests,releases;
                static boolean music;
                boolean isMusicActive(){return music;}
                AudioFocusManager(Object c,Runnable onLoss, boolean cue){loss=onLoss;}
                boolean requestAudioFocus(){requests++;return grant;}
                void releaseAudioFocus(){releases++;}
              }
              public class Probe extends AudioFocusManager {
                Probe(){super(null,null,true);}
                static void check(boolean ok,String reason){if(!ok)throw new AssertionError(reason);}
                public static void main(String[] args){
                  var w=new MediaPlayerWrapper(new android.content.Context());
                  var p=android.media.MediaPlayer.instance;
                  var clips=List.of(new File("one"),new File("two"));
                  w.playback(clips);p.ready.accept(p);
                  check(requests==1&&p.starts==1,"cue started without navigation focus");
                  p.done.accept(p);p.ready.accept(p);
                  check(requests==1&&releases==0&&p.starts==2,"ducking toggled between words");
                  p.done.accept(p);check(releases==1,"sequence leaked focus");
                  grant=false;w.playback(1);p.ready.accept(p);
                  check(p.starts==2&&releases==1,"denied cue played or abandoned foreign focus");
                  grant=true;w.playback(clips);p.ready.accept(p);p.done.accept(p);loss.run();
                  p.ready.accept(p);check(!p.playing&&p.starts==3&&releases==2,"lost focus resurrected clip");
                  p.fail=true;w.playback(2);p.ready.accept(p);check(releases==3,"start error leaked focus");
                  p.fail=false;w.playback(3);p.ready.accept(p);p.error.onError(p,1,1);
                  check(releases==4,"decoder error leaked focus");
                  w.playback(4);p.ready.accept(p);w.stop();
                  w.playback(clips);
                  var staleReady=p.ready;
                  var staleDone=p.done;
                  var staleError=p.error;
                  w.stop();
                  w.playback(42);
                  int played=p.starts;
                  staleReady.accept(p);staleDone.accept(p);staleError.onError(p,1,1);
                  check(p.starts==played,"obsolete clip started a replacement before it was ready");
                  p.ready.accept(p);
                  check(p.starts==played+1,"obsolete completion retired the new warning");
                  check(w.hasActiveCue(42)&&!w.hasActiveCue(1),"camera identity lost");
                  w.stop();
                  int[] backups={0};
                  Runnable fallback=()->{backups[0]++;w.playback(99);};
                  w.playback(clips,fallback);
                  var broken=p.error;
                  broken.onError(p,1,1);broken.onError(p,1,1);
                  check(backups[0]==1&&w.hasActiveCue(99),"first decoder failure did not queue exactly one backup");
                  w.playback(clips,fallback);p.ready.accept(p);p.done.accept(p);p.error.onError(p,1,1);
                  check(backups[0]==1&&releases==7,"second clip failed after the direction began");
                  grant=false;w.playback(clips,fallback);p.ready.accept(p);p.error.onError(p,1,1);
                  grant=true;w.playback(clips,fallback);loss.run();p.error.onError(p,1,1);
                  check(backups[0]==1&&!w.hasActiveCue(99),"loss or denial triggered fallback");
                  w.playback(clips,fallback);p.fail=true;p.ready.accept(p);p.fail=false;
                  check(backups[0]==2&&w.hasActiveCue(99)&&releases==8,"failed first start without backup");
                  w.playback(clips,fallback);w.release();p.error.onError(p,1,1);
                  check(backups[0]==2&&releases==8,"stop/release leaked or double-abandoned focus");
                  for(int mode=0;mode<5;mode++){
                    var end=new MediaPlayerWrapper(new android.content.Context());
                    var player=android.media.MediaPlayer.instance;
                    end.playback(clips,()->{throw new AssertionError("backup after arrival");});
                    end.finishArrival();
                    check(player.closes==0,"arrival closed while preparing");
                    var guard=app.organicmaps.sdk.util.concurrency.UiThread.guard;
                    int before=releases;
                    if(mode==0){
                      player.ready.accept(player);player.done.accept(player);
                      check(player.closes==0,"closed during sequence");
                      player.ready.accept(player);player.done.accept(player);
                      check(releases==before+1,"leaked arrival focus");
                    }else if(mode==1)player.error.onError(player,1,1);
                    else if(mode==2)guard.run();
                    else if(mode==3)MediaPlayerWrapper.cancelArrival();
                    else {player.ready.accept(player);loss.run();}
                    player.ready.accept(player);MediaPlayerWrapper.cancelArrival();guard.run();
                    check(player.closes==1&&app.organicmaps.sdk.util.concurrency.UiThread.guard==null,
                          "arrival did not close exactly once");
                  }
                  music=true;
                  var delayed=new MediaPlayerWrapper(new android.content.Context());
                  var player=android.media.MediaPlayer.instance;
                  delayed.playback(99);player.ready.accept(player);delayed.playback(99);
                  check(player.starts==0,"cue jumped the fade");
                  delayed.playback(100);player.ready.accept(player);
                  check(player.starts==0,"replacement jumped the fade");
                  loss.run();app.organicmaps.sdk.util.concurrency.UiThread.lead.run();
                  check(player.starts==0,"cue survived loss");
                  delayed.playback(clips);player.ready.accept(player);
                  app.organicmaps.sdk.util.concurrency.UiThread.lead.run();
                  player.done.accept(player);player.ready.accept(player);
                  check(player.starts==2&&player.levels==2,"clip timing or gain");delayed.release();
                }
              }'''
        }, 'app.organicmaps.sdk.sound.Probe')

    def test_failed_boot_bind_cannot_mute_future_navigation(self):
        source = (SOUND / 'TtsPlayer.java').read_text()
        route = (ROOT / 'libs/routing/src/main/java/app/organicmaps/routing/NavigationService.java').read_text()
        self.assertIn('TtsPlayer.INSTANCE.prepareForActiveNavigation(this, RoutingController.get()::isNavigating)', route)
        destroy = route.split('void onDestroy()')[1].split('void onLowMemory()')[0]
        self.assertIn('TtsPlayer.INSTANCE.cancelNavigationPreparation()', destroy)
        activity = (ROOT / 'app/src/main/java/app/organicmaps/MwmActivity.java').read_text()
        planning = activity.split('void onPlanningStarted()')[1].split('void onResetToPlanningState()')[0]
        self.assertIn('TtsPlayer.INSTANCE.prepareForRoutePlanning(this)', planning)
        timeout = next(line.strip() for line in source.splitlines() if 'long INIT_TIMEOUT_MS =' in line)
        lifecycle = source[source.index('  private void lockDown()'):source.index('  public void initialize(')]
        preferred = source[source.index('  private boolean useSavedVoice('):
                           source.index('  private static void requireTtsSuccess(')]
        pkg = 'app/organicmaps/sdk/sound/'
        run_probe({
            'android/speech/tts/TextToSpeech.java': '''package android.speech.tts;
              public class TextToSpeech {
                public static final int LANG_MISSING_DATA=-1, LANG_AVAILABLE=0;
                public int calls;
                public int isLanguageAvailable(java.util.Locale l){calls++;return LANG_AVAILABLE;}
              }''',
            pkg+'LanguageData.java': (SOUND/'LanguageData.java').read_text(),
            pkg+'Recovery.java': '''package app.organicmaps.sdk.sound;
import android.speech.tts.TextToSpeech;
import java.util.List;
import java.util.function.BooleanSupplier;
public class Recovery {
  ''' + timeout + '''
  static final String TAG="";
  Runnable mNavigationPreparation,listener;
  void addStateChangedListener(Runnable task){if(listener!=null)throw new AssertionError();listener=task;}
  void removeStateChangedListener(Runnable task){if(listener==task)listener=null;}
  static class Logger {static void i(Object... args){}}
  static class UiThread {
    static long delay;
    static Runnable pending;
    static void runLater(Runnable r,long d){if(pending!=null)throw new AssertionError();pending=r;delay=d;}
    static void cancelDelayedTasks(Runnable r){if(r==pending)pending=null;}
  }
  @interface NonNull {}
  static class Config {
    static boolean isInCar(){return true;}
    static class TTS {
      static String lang="es-MX";static String getLanguage(){return lang;}
      static boolean enabled=true;
      static boolean isEnabled(){return enabled;}
    }
  }
  static class TextUtils {static boolean isEmpty(String s){return s==null||s.isEmpty();}}
  static class Pair<A,B> {A first;B second;Pair(A a,B b){first=a;second=b;}}
  static class SystemClock {static long now=10000;static long elapsedRealtime(){return now;}}
  static class Context {Context getApplicationContext(){return this;}}
  boolean mInitializing,mUnavailable,mHasUsableLanguage,ready;
  int mInitGeneration,binds,stops;
  long mInitStartedMs;
  boolean isReady(){return ready;}
  void updateTurnNotifications(boolean enabled){}
  void setEnabled(boolean b){throw new AssertionError("failed bind rewrote the voice preference");}
  void shutdownTts(){stops++;}
  void initialize(Context c){if(mUnavailable||mInitializing)throw new AssertionError();binds++;}
  List<Pair<String,String>> getSupportedLanguages(){
    return List.of(new Pair<>("en","English"),new Pair<>("es-ES:es","Spain"),new Pair<>("es-MX:es-MX","Mexico"));
  }
  boolean setLanguageInternal(LanguageData v){return v.locale.getCountry().equals("MX");}
''' + lifecycle + preferred + '''
  public static void main(String[] args){
    var p=new Recovery();
    var c=new Context();
    p.lockDown();p.prepareForNavigation(c);
    if(p.binds!=1||p.stops!=1||p.mInitGeneration!=1)throw new AssertionError("boot admission failed");
    p.mInitializing=true;p.mInitStartedMs=9800;p.prepareForNavigation(c);
    if(p.binds!=1||p.stops!=1)throw new AssertionError("duplicate bind");
    p.mInitStartedMs=0;p.prepareForNavigation(c);
    if(p.binds!=2||p.stops!=2)throw new AssertionError("hung bind not replaced");
    p.ready=true;p.prepareForNavigation(c);
    if(p.binds!=2||p.stops!=2)throw new AssertionError("healthy voice replaced");
    p.ready=false;p.mUnavailable=true;
    Config.TTS.enabled=false;p.prepareForRoutePlanning(c);
    if(p.binds!=2)throw new AssertionError("muted preview");
    Config.TTS.enabled=true;p.prepareForRoutePlanning(c);
    if(p.binds!=3)throw new AssertionError("missed preview recovery");
    p.mInitializing=true;p.mInitStartedMs=6500;
    p.prepareForRoutePlanning(c);
    p.prepareForActiveNavigation(c,()->true);
    if(UiThread.delay!=1500||p.binds!=3)throw new AssertionError("renewed deadline");
    Runnable old=p.listener;
    p.mInitializing=false;p.lockDown();p.listener.run();
    if(p.binds!=4||p.listener!=null||UiThread.pending!=null)throw new AssertionError("late failure");
    p.mInitializing=true;p.prepareForActiveNavigation(c,()->true);
    old.run();
    if(p.binds!=4||p.listener==null)throw new AssertionError("stale callback");
    SystemClock.now+=1500;UiThread.pending.run();
    if(p.binds!=5||p.listener!=null||UiThread.pending!=null)throw new AssertionError("hung handoff");
    p.mInitializing=true;p.mInitStartedMs=SystemClock.now;p.prepareForActiveNavigation(c,()->false);
    p.mInitializing=false;p.lockDown();p.listener.run();
    if(p.binds!=5||p.listener!=null||UiThread.pending!=null)throw new AssertionError("cancelled route");
    p.prepareForActiveNavigation(c,()->true);
    if(p.binds!=6||p.listener!=null||UiThread.pending!=null)throw new AssertionError("recursive retry");
    var tts=new TextToSpeech();
    if(!p.useSavedVoice(tts)||tts.calls!=1)throw new AssertionError("unrelated voice probes");
    Config.TTS.lang="missing";
    if(p.useSavedVoice(tts)||tts.calls!=1)throw new AssertionError("arbitrary locale selected");
  }
}
'''
        }, 'app.organicmaps.sdk.sound.Recovery')

    def test_failed_language_selection_cannot_settle_a_replacement_bind(self):
        src = (SOUND / 'TtsPlayer.java').read_text()
        callback = src[src.index('  private void handleInitializationResult('):
                       src.index('  private boolean useSavedVoice(')]
        refresh = src[src.index('  public @NonNull List<LanguageData> refreshLanguages('):
                      src.index('  @NonNull\n  private List<Pair<String, String>> getSupportedLanguages(')]
        run_probe({'Init.java': '''
import java.util.ArrayList;
import java.util.List;
public class Init {
  @interface NonNull {}
  static class Context {}
  static class TextToSpeech {
    static final int SUCCESS=0;
    static class Engine {static final String KEY_PARAM_VOLUME="volume";}
    int setSpeechRate(float rate){return SUCCESS;}
    int setAudioAttributes(Object attr){return SUCCESS;}
    int setOnUtteranceProgressListener(Object listener){return SUCCESS;}
  }
  static class Config {
    static boolean isInCar(){return true;}
    static class TTS {static boolean isEnabled(){return true;} static float getVolume(){return 1;}}
  }
  static class AudioFocusManager {
    static Object AUDIO_ATTRIBUTES;
    AudioFocusManager(Context c,Runnable stop){}
  }
  static class Logger {static void i(Object... args){} static void e(Object... args){}}
  static class Bundle {void putFloat(String key,float value){}}
  static class LanguageData {}
  final String TAG="init"; final float SPEECH_RATE=1;
  final Bundle mParams=new Bundle();
  Runnable sOnReloadCallback; Object mUtteranceProgressListener;
  AudioFocusManager mAudioFocusManager;
  TextToSpeech mTts=new TextToSpeech();
  int mInitGeneration,notices,updates,scenario;
  boolean mInitializing=true,mHasUsableLanguage,mUnavailable,mReloadTriggered;
  void stop(){}
  void shutdownTts(){throw new AssertionError("shut down replacement");}
  void lockDown(){throw new AssertionError("locked down replacement");}
  void notifyStateChanged(){notices++;}
  void updateTurnNotifications(boolean enabled){updates++;}
  void requireTtsSuccess(String operation,int result){if(result!=0)throw new AssertionError(operation);}
  String getState(){return "state";}
  // A synchronous failure listener starts another engine before the old language call returns.
  void replace(){mTts=new TextToSpeech();mInitGeneration++;mInitializing=true;}
  boolean useSavedVoice(TextToSpeech tts){
    if(scenario==1)replace();
    if(scenario==3){replace();throw new IllegalStateException("old engine");}
    return scenario==0;
  }
  LanguageData refreshLanguagesInternal(List<LanguageData> list){return new LanguageData();}
  boolean setLanguage(LanguageData lang){if(scenario==2)replace();return scenario!=2;}
''' + callback + refresh + '''
  public static void main(String[] args){
    for(int scenario=1;scenario<=3;scenario++){
      Init p=new Init();p.scenario=scenario;
      Context c=new Context();
      p.handleInitializationResult(c,0,0);
      if(!p.mInitializing||p.mInitGeneration!=1||p.notices!=0||p.updates!=0||p.mAudioFocusManager!=null)
        throw new AssertionError("replacement changed by old language selection "+scenario);
      p.handleInitializationResult(c,0,-1);
      p.scenario=0;p.handleInitializationResult(c,1,0);
      if(p.mInitializing||!p.mHasUsableLanguage||p.notices!=1||p.updates!=1||p.mAudioFocusManager==null)
        throw new AssertionError("current engine did not finish normally");
    }
    Init ordinary=new Init();ordinary.scenario=4;
    ordinary.handleInitializationResult(new Context(),0,0);
    if(!ordinary.mHasUsableLanguage||ordinary.notices!=1||ordinary.updates!=1)
      throw new AssertionError("initial scan should publish only the configured voice");
    ordinary.refreshLanguages();
    if(ordinary.notices!=2||ordinary.updates!=2)throw new AssertionError("lost settings refresh");
  }
}
'''}, 'Init')

    def test_voice_action_is_explicit_even_if_engine_changes(self):
        src = (ROOT / 'app/src/main/java/app/organicmaps/widget/menu/NavMenu.java').read_text()
        action = src[src.index('  private void applyVoiceAction('):src.index('  private void onStopClicked()')]
        src = (SOUND / 'TtsPlayer.java').read_text()
        state = src[src.index('  public enum State'):src.index('  TtsPlayer()')]
        run_probe({'Menu.java': '''
public class Menu {
  @interface NonNull {}
  static class TtsPlayer {
''' + state + '''
    static State live;
    static Boolean enabled;
    static State getState(){return live;}
    static void setEnabled(boolean value){enabled=value;}
  }
  Menu mNavMenuListener=this;
  int settings;
  void onTtsVoiceSettingsClicked(){settings++;}
''' + action + '''
  public static void main(String[] args){
    for(var shown:TtsPlayer.State.values()){
      for(var now:TtsPlayer.State.values()){
        Menu m=new Menu();
        TtsPlayer.live=now;
        TtsPlayer.enabled=null;
        m.applyVoiceAction(shown);
        if(shown.isReady() && now.isReady()){
          if(TtsPlayer.enabled!=(shown==TtsPlayer.State.READY_OFF)||m.settings!=0)
            throw new AssertionError("stale action reversed voice intent");
        }else if(m.settings!=1||TtsPlayer.enabled!=null)throw new AssertionError("missing voice recovery");
      }
    }
  }
}
'''}, 'Menu')

    def test_language_install_respects_current_incar_mute(self):
        src = (ROOT / 'app/src/main/java/app/organicmaps/settings/VoiceInstructionsSettingsFragment.java').read_text()
        installed = src[src.index('  private void onInstallDataResult()'):src.index('  private void enableListeners(')]
        select = src[src.index('  private void setLanguage(@NonNull'):src.index('  private void showVoiceControls(')]
        run_probe({'Language.java': '''
import java.util.Map;
public class Language {
  @interface NonNull {}
  static class BuildConfig {static boolean IS_IN_CAR=true;}
  static class LanguageData {boolean downloaded=true;}
  static class TtsPlayer {
    static final TtsPlayer INSTANCE=new TtsPlayer();
    static boolean enabled,success=true;
    static int writes,selections;
    static void setEnabled(boolean value){writes++;enabled=value;}
    boolean setLanguage(LanguageData lang){selections++;return success;}
  }
  final String mSelectedLanguage="en";
  final LanguageData lang=new LanguageData();
  final Map<String,LanguageData> mLanguages=Map.of(mSelectedLanguage,lang);
  int updates;
  void updateTts(){updates++;}
''' + installed + select + '''
  public static void main(String[] args){
    Language s=new Language();
    s.setLanguage(s.lang);
    if(TtsPlayer.enabled||TtsPlayer.writes!=0||TtsPlayer.selections!=1||s.updates!=1)
      throw new AssertionError("choosing a language unmuted navigation");
    TtsPlayer.enabled=true;
    s.onInstallDataResult();
    if(!TtsPlayer.enabled||TtsPlayer.writes!=0||TtsPlayer.selections!=2)
      throw new AssertionError("voice install changed enabled preference");
    TtsPlayer.enabled=false;
    s.onInstallDataResult();
    if(TtsPlayer.enabled||TtsPlayer.writes!=0||TtsPlayer.selections!=3)
      throw new AssertionError("late install overrode mute");
    s.lang.downloaded=false;
    s.onInstallDataResult();
    if(TtsPlayer.selections!=3)throw new AssertionError("selected absent voice");
    s.lang.downloaded=true;
    BuildConfig.IS_IN_CAR=false;
    TtsPlayer.success=false;
    s.setLanguage(s.lang);
    if(TtsPlayer.enabled||TtsPlayer.writes!=0)throw new AssertionError("failed selection unmuted");
    TtsPlayer.success=true;
    s.setLanguage(s.lang);
    if(!TtsPlayer.enabled||TtsPlayer.writes!=1)throw new AssertionError("standard flavour changed");
  }
}
'''}, 'Language')

    def test_parked_test_requires_explicit_enable_and_waits_for_engine(self):
        src = (ROOT / 'app/src/main/java/app/organicmaps/settings/VoiceInstructionsSettingsFragment.java').read_text()
        controls = src[src.index('  private void showVoiceControls('):src.index('  private void updateTts()')]
        listener = src[src.index('  public void onResume()'):src.index('  @Override\n  public void onStop()')]
        click = src.split('mTtsVoiceTest.setOnPreferenceClickListener(pref -> {', 1)[1].split('\n    });', 1)[0]
        src = (SOUND / 'TtsPlayer.java').read_text()
        state = src[src.index('  public enum State'):src.index('  TtsPlayer()')]
        run_probe({'Settings.java': '''
import java.util.List;
class Fragment {public void onResume(){}}
public class Settings extends Fragment {
  static class TtsPlayer {
''' + state + '''
    static TtsPlayer INSTANCE=new TtsPlayer();
    static State state=State.UNAVAILABLE;
    static Runnable listener;
    static int spoken,binds;
    static State getState(){return state;}
    static boolean isEnabled(){return state==State.READY_ON;}
    static void setEnabled(boolean value){state=value?State.READY_ON:State.READY_OFF;}
    static void removeStateChangedListener(Runnable r){if(listener==r)listener=null;}
    static void addStateChangedListener(Runnable r){if(listener!=null)throw new AssertionError();listener=r;}
    void prepareForNavigation(Object context){binds++;state=State.INITIALIZING;}
    void playTurnNotifications(String[] text){throw new AssertionError("no result tracking");}
    void testVoice(String text,Runnable callback){if(!isEnabled()||!text.equals("test"))throw new AssertionError();spoken++;}
  }
  static class BuildConfig {static boolean IS_IN_CAR=true;}
  static class R {static class string {
    static int prefs_languages_information=1,prefs_languages_information_off=2,in_car_navigation_voice_test=3,
        pref_tts_test_voice_title=4,pref_tts_playing_test_voice=5;
  }}
  static class Widget {
    boolean visible,checked;int title;
    void setTitle(int t){title=t;}
    void setChecked(boolean b){checked=b;}
    void setVisible(boolean b){visible=b;}
  }
  static class Utils {static void showSnackbar(Object v,int id){}}
  int getString(int id){return id;}
  void updateGoogleTtsInfoSummary(int id){}
  Object requireContext(){return this;}
  Object view;
  Widget mTtsPrefLanguages=new Widget(),mTtsPrefStreetNames=new Widget(),mTtsVolume=new Widget(),
         mTtsVoiceTest=new Widget(),mTtsPrefEnabled=new Widget();
  List<String> mTtsTestStringArray=List.of("test");
  int mTestStringIndex;
  boolean mTestEnablesVoice;
  Runnable mTestResult=()->{},mVoiceReady=this::onVoiceReady;
  void updateTts(){
    if(TtsPlayer.listener!=null)TtsPlayer.listener.run();
    showVoiceControls(TtsPlayer.isEnabled());
  }
''' + controls + listener + '''
  boolean click(){
''' + click + '''
  }
  public static void main(String[] args){
    Settings s=new Settings();
    s.onResume();
    if(s.click()||TtsPlayer.binds!=1||TtsPlayer.listener==null)throw new AssertionError("early test");
    TtsPlayer.state=TtsPlayer.State.READY_OFF;
    TtsPlayer.listener.run();
    if(TtsPlayer.listener!=null||!s.mTtsVoiceTest.visible||s.mTtsVoiceTest.title!=3||TtsPlayer.isEnabled())
      throw new AssertionError("settings lost mute or failed to recover after bind");
    if(!s.click()||!s.mTtsPrefEnabled.checked||s.mTtsVoiceTest.title!=4||TtsPlayer.spoken!=1)
      throw new AssertionError("explicit test did not enable speech");
    TtsPlayer.setEnabled(false);
    if(s.click()||TtsPlayer.isEnabled()||TtsPlayer.spoken!=1)throw new AssertionError("stale test unmuted");
    s.onResume();
    if(TtsPlayer.binds!=1)throw new AssertionError("healthy engine rebound");
  }
}
'''}, 'Settings')

    def test_natural_arrival_keeps_only_accepted_final_audio(self):
        service = (ROOT / 'libs/routing/src/main/java/app/organicmaps/routing/NavigationService.java').read_text()
        destroy = service[service.index('  public void onDestroy()'):service.index('  public void onLowMemory()')]
        guidance = service[service.index('  private void updateGuidance()'):]
        restart = service.split('    sStartRequested = true;\n    if (mNaturalArrival)', 1)[1].split('    if (!mPreparedSpeech)', 1)[0]
        run_probe({'Arrival.java': '''
public class Arrival {
  static boolean sStartRequested;
  static Object mNotificationBuilder;
  boolean mPreparedSpeech, mHasPublishedNavigationUpdate, mNaturalArrival, mArrivalSpeech, mArrivalCue;
  long mLastNotificationUpdateTimeMs;
  int mLastNotificationTurnResId, stopped;
  String mLastNotificationStreet;
  static String TAG = "";
  static class Logger {static void i(Object... args){}}
  Arrival sOrganicMaps=this;
  Arrival getLocationHelper(){return this;}
  void removeListener(Arrival client){}
  void stopSelf(){stopped++;}
  static class RoutingController {
    static final RoutingController s=new RoutingController();
    static RoutingController get(){return s;}
    boolean navigating;
    boolean isNavigating(){return navigating;}
    void cancel(){navigating=false;}
  }
  enum CarDirection { ReachedYourDestination, Left }
  static class RoutingInfo { CarDirection carDirection=CarDirection.Left; }
  static class NavigationNotification {
    enum Event { MANEUVER, SPEED_CAMERA }
    enum Stage { ADVANCE, IMMEDIATE }
    Stage stage=Stage.IMMEDIATE;
    Stage getStage(){return stage;}
    Event event=Event.MANEUVER;
    Event getEvent(){return event;}
    String[] getTexts(){return new String[]{"arrival"};}
  }
  static class Framework {
    static boolean finished;
    static NavigationNotification event;
    static RoutingInfo info=new RoutingInfo();
    static NavigationNotification nativeGenerateNotifications(boolean option){return event;}
    static RoutingInfo takeNavigationUpdate(){return info;}
    static boolean nativeIsRouteFinished(){return finished;}
  }
  static class Config {
    static boolean car=true;
    static boolean isInCar(){return car;}
    static class TTS {static boolean getAnnounceStreets(){return false;}}
  }
  static class TtsPlayer {
    static final TtsPlayer INSTANCE=new TtsPlayer();
    enum State { READY_ON, OFF }
    static State state;
    static State getState(){return state;}
    boolean active;
    void stop(){active=false;}
    void cancelNavigationPreparation(){}
    void finishArrival(){}
  }
  static class OfflineNavigationVoicePack {
    enum GpsSignalEvent { NONE }
    enum Mode { OFF, VOICE }
    GpsSignalEvent onLocationUpdated(){return GpsSignalEvent.NONE;}
    static boolean isCriticalEvent(RoutingInfo r){return false;}
    static Mode getMode(Arrival app){return Mode.VOICE;}
    static boolean hasNotifications(String[] n){return n!=null;}
  }
  OfflineNavigationVoicePack mGpsSignalState=new OfflineNavigationVoicePack();
  static class TtsFallbackPolicy {static boolean shouldPlayFallback(TtsPlayer.State s,boolean car){return car;}}
  boolean accepted=true, cue;
  boolean playDirection(String[] words,boolean backup){return TtsPlayer.INSTANCE.active=accepted;}
  boolean playFallback(Object... args){return cue=accepted;}
  Arrival mPlayer=this;
  void release(){cue=false;}
  void stop(){cue=false;}
  void finishArrival(){}
  void restart(){if(mNaturalArrival)''' + restart + '''}
''' + destroy.split('  @Override')[0] + guidance.split('    if (routingInfo == null)')[0] + '''
  }
  public static void main(String[] args) {
    for(boolean speech:new boolean[]{true,false})for(int mode=0;mode<7;mode++) {
      Arrival a=new Arrival();
      RoutingController.s.navigating=true;
      TtsPlayer.state=speech?TtsPlayer.State.READY_ON:TtsPlayer.State.OFF;
      Framework.event=new NavigationNotification();
      if(mode==2)Framework.event.event=NavigationNotification.Event.SPEED_CAMERA;
      if(mode==6)Framework.event.stage=NavigationNotification.Stage.ADVANCE;
      Framework.info.carDirection=mode==3?CarDirection.ReachedYourDestination:CarDirection.Left;
      Framework.finished=mode!=1 && mode!=3 && mode!=4;
      a.accepted=mode!=5;
      a.updateGuidance();
      if(mode==3||mode==4){Framework.event=null;Framework.finished=true;a.updateGuidance();}
      if(mode==1)RoutingController.s.cancel();
      if(RoutingController.s.navigating || (mode!=1 && a.stopped!=1))throw new AssertionError("held route");
      a.onDestroy();
      boolean keep=mode==0||mode==3;
      if(TtsPlayer.INSTANCE.active!=(keep&&speech)||a.cue!=(keep&&!speech))
        throw new AssertionError("service teardown speech="+speech+" mode="+mode);
      TtsPlayer.INSTANCE.stop();
      Arrival reused=new Arrival();
      reused.mNaturalArrival=true;reused.mArrivalSpeech=speech;reused.mArrivalCue=!speech;
      reused.cue=!speech;TtsPlayer.INSTANCE.active=speech;
      reused.restart();
      if(reused.mNaturalArrival||reused.mArrivalSpeech||reused.mArrivalCue||reused.cue||TtsPlayer.INSTANCE.active)
        throw new AssertionError("arrival state crossed route boundary");
      TtsPlayer.INSTANCE.active=true;reused.restart();
      if(!TtsPlayer.INSTANCE.active)throw new AssertionError("duplicate start interrupted active route");
      TtsPlayer.INSTANCE.stop();
    }
  }
}
'''}, 'Arrival')

    def test_engine_failure_allows_one_current_route_tone_only(self):
        src = (SOUND / 'TtsPlayer.java').read_text()
        completion = src[src.index('  private enum Completion'):src.index('  }', src.index('  private enum Completion')) + 3]
        stop = src[src.index('  private void handleStop('):src.index('  private boolean mInitializing;')]
        close = src[src.index('  private void failClosedForEngine('):src.index('  private void releaseAudioFocusSafely()')]
        post = src[src.index('  private void postSpeechFailure('):src.index('  private boolean speakSequence(')]
        route = (ROOT / 'libs/routing/src/main/java/app/organicmaps/routing/NavigationService.java').read_text()
        failure = route[route.index('  private boolean playDirection('):route.index('  private void onLocationUnavailable()')]
        run_probe({'Cue.java': '''
import java.util.concurrent.atomic.AtomicInteger;
public class Cue {
  @interface NonNull {}
  @interface Nullable {}
  static class UiThread {
    static java.util.ArrayDeque<Runnable> pending=new java.util.ArrayDeque<>();
    static void runLater(Runnable r){pending.add(r);}
    static void run(Runnable r){r.run();}
    static void flush(){while(!pending.isEmpty())pending.removeFirst().run();}
  }
  static class Logger {static void i(Object...args){} static void e(Object...args){} static void w(Object...args){}}
  int mInitGeneration;
  boolean mInitializing;
  void lockDown(){}
  void notifyStateChanged(){}
  static class TextToSpeech {void shutdown(){}}
  TextToSpeech mTts=new TextToSpeech();
  Object mAudioFocusManager;
  void clearPlaybackCheckLocked(){}
  static class SystemClock {static long now=1;static long elapsedRealtime(){return now;}}
  static class OfflineNavigationVoicePack {
    enum Mode {OFF,TONE_ALERTS,TONE_ALL,VOICE}
    static Mode mode=Mode.TONE_ALL;
    static Mode getMode(Cue c){return mode;}
  }
  static class RoutingController {
    static boolean navigating=true;
    static RoutingController get(){return new RoutingController();}
    boolean isNavigating(){return navigating;}
  }
  int sTtsFallbackSoundResId=99,tones;
  String TAG="";
  void finishVoiceTestLocked(Completion completion){}
  Cue mPlayer=this;
  static class R {static class raw {static int speed_cams_beep=42;}}
  boolean camera;
  int stopped;
  void stop(){stopped++;}
  static class TtsPlayer {
    static final TtsPlayer INSTANCE=new TtsPlayer();
    static boolean admitted;
    boolean playTurnNotifications(String[] texts, Runnable backup){return admitted;}
  }
  boolean hasActiveCue(int id){return camera&&id==42;}
  static boolean enabled=true;
  boolean mPreparedSpeech=true, held;
  void playback(int id){if(held||id!=99)throw new AssertionError("wrong cue");tones++;}
  Object mPlaybackLock=new Object();
  AtomicInteger mUtteranceGeneration=new AtomicInteger(1);
  java.util.List<String> mPendingUtterances=new java.util.ArrayList<>();
  Runnable mSpeechFailure;
  long mSpeechStartMs;
  boolean isUtteranceForGeneration(String id,int g){return id.startsWith(g+":");}
  static class Config {
    static boolean isInCar(){return true;}
    static class TTS {static boolean isEnabled(){return enabled;}}
  }
  void releaseAudioFocusSafely(){held=false;}
  void arm(int size){
    held=true;mSpeechStartMs=SystemClock.now;mSpeechFailure=this::onSpeechFailure;mPendingUtterances.clear();
    for(int i=0;i<size;++i)mPendingUtterances.add(mUtteranceGeneration.get()+":"+i);
  }
''' + completion + stop + post + close + failure + '''
  public static void main(String[] args){
    Cue c=new Cue();
    String[] turn={"left"};
    c.playDirection(turn,true);
    if(c.stopped!=0)throw new AssertionError("denied speech displaced existing cue");
    TtsPlayer.admitted=true;c.camera=true;c.playDirection(turn,false);c.onSpeechFailure();c.camera=false;
    if(c.stopped!=0)throw new AssertionError("camera alert displaced");
    c.playDirection(turn,true);
    if(c.stopped!=1)throw new AssertionError("stale ordinary cue not retired");
    c.onVoiceClipFailure(SystemClock.now);
    OfflineNavigationVoicePack.mode=OfflineNavigationVoicePack.Mode.VOICE;
    c.onVoiceClipFailure(SystemClock.now-2001);
    c.onVoiceClipFailure(SystemClock.now);
    if(c.tones!=1)throw new AssertionError("stale, duplicate or missing clip error tone");
    c.tones=0;
    c.arm(1);c.handleStop("1:0",Completion.ERROR);c.handleStop("1:0",Completion.ERROR);
    UiThread.flush();if(c.tones!=1)throw new AssertionError("missing cue");
    c.arm(2);c.handleStop("1:0",Completion.DONE);c.handleStop("1:1",Completion.ERROR);
    if(!UiThread.pending.isEmpty()||c.held)throw new AssertionError("partial completion");
    c.arm(2);c.handleStop("1:0",Completion.ERROR);c.handleStop("1:0",Completion.ERROR);
    c.handleStop("1:8",Completion.DONE);
    if(!c.held||!UiThread.pending.isEmpty())throw new AssertionError("duplicate consumed next part");
    c.handleStop("1:1",Completion.DONE);
    if(c.held||!UiThread.pending.isEmpty())throw new AssertionError("final part did not release");
    c.arm(2);c.handleStop("1:1",Completion.STOPPED);c.handleStop("1:0",Completion.ERROR);
    if(c.held||!UiThread.pending.isEmpty())throw new AssertionError("cancellation held focus or cued");
    c.arm(1);c.handleStop("1:0",Completion.ERROR);c.mUtteranceGeneration.incrementAndGet();UiThread.flush();
    c.arm(1);c.handleStop("1:0",Completion.ERROR);if(!c.held)throw new AssertionError("stale callback");
    c.handleStop("2:0",Completion.ERROR);SystemClock.now+=2001;UiThread.flush();
    c.arm(1);c.handleStop("2:0",Completion.ERROR);c.enabled=false;UiThread.flush();c.enabled=true;
    c.arm(1);c.handleStop("2:0",Completion.ERROR);RoutingController.navigating=false;UiThread.flush();
    RoutingController.navigating=true;
    c.arm(1);c.handleStop("2:0",Completion.ERROR);c.mPreparedSpeech=false;UiThread.flush();c.mPreparedSpeech=true;
    for(var mode:OfflineNavigationVoicePack.Mode.values()){
      OfflineNavigationVoicePack.mode=mode;c.arm(1);c.handleStop("2:0",Completion.ERROR);UiThread.flush();
    }
    if(c.tones!=3)throw new AssertionError("route, mode or freshness guard");
    OfflineNavigationVoicePack.mode=OfflineNavigationVoicePack.Mode.TONE_ALL;
    var error=new IllegalStateException();
    c.arm(1);c.handleStop("2:0",Completion.ERROR);
    c.failClosedForEngine(0,"queue",error,2);UiThread.flush();
    if(c.tones!=4||c.held)throw new AssertionError("synchronous error and throw");
    c.arm(1);c.failClosedForEngine(1,"queue",error,2);UiThread.flush();
    if(c.tones!=4||!c.held)throw new AssertionError("superseded failure");
    c.failClosedForEngine(1,"queue",error,3);UiThread.flush();
    if(c.tones!=5||c.held)throw new AssertionError("first part threw");
  }
}
'''}, 'Cue')

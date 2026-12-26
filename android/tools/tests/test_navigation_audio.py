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
    def test_focus_to_first_word_and_queue_accounting(self):
        source = (SOUND / 'TtsPlayer.java').read_text()
        start = source.index('  private boolean speakSequence(')
        end = source.index('  public void stop()', start)
        run_probe({'Speech.java': '''
import java.util.concurrent.atomic.AtomicInteger;
import java.util.*;
public class Speech {
  @interface NonNull {}
  static class Config {
    static boolean car=true;
    static boolean isInCar(){return car;}
    static class TTS { static boolean isEnabled(){ return true; } }
  }
  static class Logger {static void w(Object...args){} static void d(Object...args){}}
  static class AudioFocusManager {
    boolean granted=true;
    int queries;
    boolean requestAudioFocus(){return granted;}
    boolean isMusicActive(){queries++;return true;}
  }
  class TextToSpeech {
    static final int QUEUE_FLUSH=0, QUEUE_ADD=1, SUCCESS=0;
    List<String> calls=new ArrayList<>();
    int speak(String text,int mode,Object params,String id){
      calls.add(text+mode);return SUCCESS;
    }
    int playSilentUtterance(long duration,int mode,String id){calls.add("silent"+mode);return SUCCESS;}
  }
  String makeUtteranceId(int gen,String id){return gen+":"+id;}
  void releaseAudioFocusIfCurrent(int gen){}
  void failClosedForEngine(int gen,String message,Throwable e){throw new AssertionError(e);}
  String TAG="",TTS_SILENT_UTTERANCE_ID="silent";
  Object mPlaybackLock=new Object(),mParams=new Object();
  int mInitGeneration,TTS_SPEAK_DELAY_MILLIS=50;
  AtomicInteger mUtteranceGeneration=new AtomicInteger(),mTtsQueueSize=new AtomicInteger();
  TextToSpeech mTts=new TextToSpeech();
  AudioFocusManager mAudioFocusManager=new AudioFocusManager();
''' + source[start:end] + '''
  public static void main(String[] args){
    Speech p=new Speech();
    String[] words={"first","next"};
    if(!p.speakSequence(words)||!p.mTts.calls.equals(List.of("first0","next1"))
        ||p.mTtsQueueSize.get()!=2||p.mAudioFocusManager.queries!=0)
      throw new AssertionError("InCar delayed first speech: "+p.mTts.calls);
    p.mTts.calls.clear();p.mAudioFocusManager.granted=false;
    if(p.speakSequence(words)||!p.mTts.calls.isEmpty()||p.mTtsQueueSize.get()!=0)
      throw new AssertionError("focus denial did not stop speech");
    Config.car=false;p.mAudioFocusManager.granted=true;
    if(!p.speakSequence(words)||!p.mTts.calls.equals(List.of("silent0","first1","next1"))
        ||p.mTtsQueueSize.get()!=3)throw new AssertionError("non-InCar changed");
  }
}
'''}, 'Speech')

    def test_offline_cues_share_focus_until_completion_or_loss(self):
        pkg = 'app/organicmaps/sdk/sound/'
        run_probe({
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
            }''',
            'app/organicmaps/sdk/util/log/Logger.java': '''package app.organicmaps.sdk.util.log;
              public class Logger {public static void w(Object...args){}}''',
            'android/media/MediaPlayer.java': '''package android.media;
              import java.util.function.Consumer;
              public class MediaPlayer {
                public static MediaPlayer instance;
                public MediaPlayer(){instance=this;}
                public int starts;public boolean fail,playing;
                public interface Error {boolean onError(MediaPlayer p,int a,int b);}
                public Consumer<MediaPlayer> ready,done;public Error error;
                public void setAudioAttributes(Object args){}
                public void setOnPreparedListener(Consumer<MediaPlayer> f){ready=f;}
                public void setOnCompletionListener(Consumer<MediaPlayer> f){done=f;}
                public void setOnErrorListener(Error f){error=f;}
                public void setDataSource(Object...args)throws java.io.IOException{}
                public void prepareAsync(){}public void release(){}public void reset(){playing=false;}
                public boolean isPlaying(){return playing;}public void stop(){playing=false;}
                public void start(){if(fail)throw new IllegalStateException();starts++;playing=true;}
              }''',
            pkg+'Probe.java': '''package app.organicmaps.sdk.sound;
              import java.util.List;
              import java.io.File;
              class AudioFocusManager {
                static Object AUDIO_ATTRIBUTES=new Object();
                static Runnable loss;static boolean grant=true;static int requests,releases;
                AudioFocusManager(Object c,Runnable onLoss){loss=onLoss;}
                boolean requestAudioFocus(){requests++;return grant;}
                void releaseAudioFocus(){releases++;}
              }
              public class Probe extends AudioFocusManager {
                Probe(){super(null,null);}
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
                  w.playback(4);p.ready.accept(p);w.stop();w.release();
                  check(releases==5,"stop/release leaked or double-abandoned focus");
                }
              }'''
        }, 'app.organicmaps.sdk.sound.Probe')

    def test_failed_boot_bind_cannot_mute_future_navigation(self):
        source = (SOUND / 'TtsPlayer.java').read_text()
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
public class Recovery {
  @interface NonNull {}
  static class Config {
    static boolean isInCar(){return true;}
    static class TTS {static String lang="es-MX";static String getLanguage(){return lang;}}
  }
  static class TextUtils {static boolean isEmpty(String s){return s==null||s.isEmpty();}}
  static class Pair<A,B> {A first;B second;Pair(A a,B b){first=a;second=b;}}
  static class SystemClock {static long elapsedRealtime(){return 10000;}}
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
    var tts=new TextToSpeech();
    if(!p.useSavedVoice(tts)||tts.calls!=1)throw new AssertionError("unrelated voice probes");
    Config.TTS.lang="missing";
    if(p.useSavedVoice(tts)||tts.calls!=1)throw new AssertionError("arbitrary locale selected");
  }
}
'''
        }, 'app.organicmaps.sdk.sound.Recovery')

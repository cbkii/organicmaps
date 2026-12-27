"""Exercise the Activity's real startup/retry methods with deterministic JNI and UI boundaries."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]
ACTIVITY = ROOT / 'android/app/src/main/java/app/organicmaps/DownloadResourcesLegacyActivity.java'


class WorldResourceRetryTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which('java') and shutil.which('javac'), 'requires JDK')
    def test_storage_errors_cannot_start_a_download_or_lose_retry(self):
        source = ACTIVITY.read_text()
        create = source.split('  protected void onSafeCreate(')[1].split('\n  }')[0]
        self.assertEqual(1, create.count('prepareFilesDownload(false)'))
        self.assertNotIn('nativeGetBytesToDownload()', create)
        self.assertNotIn('setContentView(', create)
        self.assertNotIn('initViewsAndListeners()', create)
        def method(declaration):
            start = source.index('  private ' + declaration)
            return source[start:source.index('\n  }', start) + 4]
        with tempfile.TemporaryDirectory() as tmp:
            harness = Path(tmp) / 'Retry.java'
            harness.write_text('''
public class Retry {
  static final int PAUSE=1, TRY_AGAIN=3, ERR_NO_MORE_FILES=-5;
  int bytes, attempts, errors, launches, action, probes, inflations;
  boolean api;
  static class BuildConfig { static boolean IS_IN_CAR=true; }
  static class Factory { static boolean isStartedForApiResult(boolean api) { return api; } }
  boolean getIntent() { return api; }
  void initDownloadUi() { inflations++; }
  boolean mAreResourcesDownloaded;
  final Object mResourcesDownloadListener=new Object();
  final Progress mProgress=new Progress();
  static class Progress { void setMax(int max) {} void setProgressCompat(int v, boolean a) {} }
  int nativeGetBytesToDownload() { probes++; return bytes; }
  int nativeStartNextFileDownload(Object ignored) { attempts++; return -6; }
  void finishFilesDownload(int result) { errors++; }
  void setAction(int value) { action=value; }
  void setDownloadMessage(int ignored) {}
  void showMap() { if (mAreResourcesDownloaded) launches++; }
''' + method('boolean prepareFilesDownload(') + method('void onTryAgainClicked(') + method('void doDownload(') + '''
  public static void main(String[] args) {
    for (boolean car : new boolean[]{true,false}) for(boolean api : new boolean[]{true,false}) {
      BuildConfig.IS_IN_CAR=car;
      for(int bytes : new int[]{0,10,-1}) {
        Retry r=new Retry();
        r.api=api;
        r.bytes=bytes;
        boolean pending=r.prepareFilesDownload(false);
        if (!pending) r.showMap();
        int expected=car && !api && bytes==0 ? 0 : 1;
        if (r.inflations!=expected || r.probes!=1 || pending!=(bytes>0)
            || r.launches!=(bytes==0?1:0) || r.errors!=(bytes<0?1:0))
          throw new AssertionError("startup car="+car+" api="+api+" bytes="+bytes+" inflated="+r.inflations);
      }
    }
    for (int result : new int[]{-1, -2, -3}) {
      Retry r=new Retry();
      r.bytes=result;
      r.onTryAgainClicked();
      if (r.attempts!=0 || r.errors!=1 || r.launches!=0 || r.action!=TRY_AGAIN)
        throw new AssertionError("storage error "+result+" attempted downloads "+r.attempts);
      r.bytes=100;
      r.onTryAgainClicked();
      if (r.attempts!=1 || r.action!=PAUSE || r.launches!=0) throw new AssertionError("retry");
      r.bytes=0;
      r.onTryAgainClicked();
      if (r.attempts!=1 || r.launches!=1) throw new AssertionError("already available");
    }
  }
}
''')
            subprocess.run(['javac', '--release', '17', str(harness)], check=True, timeout=30)
            subprocess.run(['java', '-cp', tmp, 'Retry'], check=True, timeout=10)

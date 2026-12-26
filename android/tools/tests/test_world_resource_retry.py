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
        def method(declaration):
            start = source.index('  private ' + declaration)
            return source[start:source.index('\n  }', start) + 4]
        with tempfile.TemporaryDirectory() as tmp:
            harness = Path(tmp) / 'Retry.java'
            harness.write_text('''
public class Retry {
  static final int PAUSE=1, TRY_AGAIN=3, ERR_NO_MORE_FILES=-5;
  int bytes, attempts, errors, launches, action;
  boolean mAreResourcesDownloaded;
  final Object mResourcesDownloadListener=new Object();
  final Progress mProgress=new Progress();
  static class Progress { void setMax(int max) {} void setProgressCompat(int v, boolean a) {} }
  int nativeGetBytesToDownload() { return bytes; }
  int nativeStartNextFileDownload(Object ignored) { attempts++; return -6; }
  void finishFilesDownload(int result) { errors++; }
  void setAction(int value) { action=value; }
  void setDownloadMessage(int ignored) {}
  void showMap() { if (mAreResourcesDownloaded) launches++; }
''' + method('boolean prepareFilesDownload(') + method('void onTryAgainClicked(') + method('void doDownload(') + '''
  public static void main(String[] args) {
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

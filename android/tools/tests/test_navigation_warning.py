"""A refresh of the map or GPS loss must not consume a camera alert."""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[3]
SDK = ROOT / 'android/sdk/src/main'
JNI = SDK / 'cpp/app/organicmaps/sdk'
SERVICE = ROOT / 'android/libs/routing/src/main/java/app/organicmaps/routing/NavigationService.java'


class NavigationWarningTest(unittest.TestCase):
    def test_navigation_service_alone_requests_the_beep(self):
        framework = (SDK / 'java/app/organicmaps/sdk/Framework.java').read_text()
        for caller, consume in (('nativeGetRouteFollowingInfo', 'false'), ('takeNavigationUpdate', 'true')):
            body = framework.split('RoutingInfo ' + caller + '()', 1)[1].split('}', 1)[0]
            self.assertIn('nativeReadRouteFollowingInfo(' + consume + ')', body)
        service = SERVICE.read_text()
        self.assertEqual(1, service.count('Framework.takeNavigationUpdate()'))
        guidance = service.split('void updateGuidance()', 1)[1].split('\n  }', 1)[0]
        self.assertIn('Framework.takeNavigationUpdate()', guidance)
        self.assertIn('Framework.nativeGetRouteFollowingInfo()', service.split('void onLocationUnavailable()')[1]
                      .split('void onLocationUpdateTimeout()')[0])

    @unittest.skipUnless(shutil.which('c++'), 'requires C++ compiler')
    def test_only_one_consumer_for_a_pending_warning_and_no_expired_warning(self):
        source = (ROOT / 'libs/routing/speed_camera_manager.cpp').read_text()
        jni = (JNI / 'routing/RoutingJni.cpp').read_text()
        take = re.search(r'static_cast<jboolean>\(([^\n]*ShouldPlayBeepSignal\(\))\)', jni).group(1)

        def member(signature):
            start = source.index(signature)
            return source[start:source.index('\n}', start) + 2]

        update = member('void SpeedCameraManager::OnLocationPositionChanged(')
        expiry = update.split('m_closestCamera.Invalidate();')[1].split('m_speedCamClearCallback();')[0]
        with tempfile.TemporaryDirectory() as tmp:
            probe = Path(tmp) / 'warning.cpp'
            probe.write_text('''
#include <cassert>
#define CHECK_THREAD_CHECKER(...)
struct SpeedCameraManager {
  bool enabled = true, m_makeVoiceSignal = true, m_makeBeepSignal = true;
  bool m_speedLimitExceeded = true, m_hasEnteredTheZone = false;
  int m_beepSignalCounter = 0, m_voiceSignalCounter = 0;
  bool Enable() const { return enabled; }
  bool BeepSignalAvailable() const { return m_makeBeepSignal && m_beepSignalCounter < 1; }
  SpeedCameraManager & GetSpeedCamManager() { return *this; }
  bool ShouldPlayBeepSignal();
  void ResetNotifications();
  void expire() {''' + expiry + '''}
};
''' + member('bool SpeedCameraManager::ShouldPlayBeepSignal()') + member('void SpeedCameraManager::ResetNotifications()') + '''
int main() {
  SpeedCameraManager rm;
  auto read = [&](bool consumeWarning) { return ''' + take + '''; };
  assert(!read(false) && !read(false));
  assert(read(true) && !read(true) && !read(false));
  assert(rm.m_beepSignalCounter == 1);
  rm.m_makeBeepSignal = true;
  assert(!read(true) && rm.m_beepSignalCounter == 1);
  rm.m_makeBeepSignal = true;
  rm.expire();
  assert(!read(true) && !rm.m_makeVoiceSignal && !rm.m_speedLimitExceeded);
  rm.enabled = false;
  rm.m_makeBeepSignal = true;
  assert(!read(true));
}
''')
            out = Path(tmp) / 'warning'
            subprocess.run(['c++', '-std=c++20', str(probe), '-o', str(out)], check=True, timeout=30)
            subprocess.run([str(out)], check=True, timeout=5)

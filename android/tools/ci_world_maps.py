"""Supply repository maps to the disposable profileable AVD and verify real task ownership."""
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

PACKAGE = 'app.organicmaps.incar.profileable'
DATA = Path(__file__).resolve().parents[2] / 'data'
RESUMED = re.compile(r'^\s*(?:mResumedActivity|ResumedActivity|topResumedActivity)\s*[:=]\s*'
                     r'ActivityRecord\{\S+ u0 (\S+) t(\d+)\b', re.MULTILINE)


def adb(*args, timeout=10):
    try:
        return subprocess.run(['adb', *args], capture_output=True, timeout=timeout, check=True).stdout
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or b'').decode(errors='replace')[-512:]
        raise RuntimeError(f'ADB {args[0]} failed ({exc.returncode}): {detail!r}') from exc


def require_emulator(package):
    if os.environ.get('GITHUB_ACTIONS') != 'true' or package != PACKAGE:
        raise RuntimeError('World fixtures require the profileable CI package')
    if adb('shell', 'getprop', 'ro.kernel.qemu').strip() != b'1':
        raise RuntimeError('Refusing a non-emulator target')


def fixture_directory(log, pid):
    # API 30 reported this directory as writable inside Maps even though the
    # shell's /sdcard directory test failed. Never take a destination from a log.
    dest = f'/storage/emulated/0/Android/data/{PACKAGE}/files'
    marker = re.compile(r'^\s*\d\d-\d\d\s+[\d:.]+\s+(\d+)\s+\d+\s+I\s+OMcore\s*:'
                        r'.*SetWritableDir\(\): Writable path =\s*(\S+)\s*$', re.MULTILINE)
    paths = {path.rstrip('/') for owner, path in marker.findall(log) if owner == pid}
    if not pid.isdigit() or int(pid) <= 0 or paths != {dest}:
        raise RuntimeError('Current profileable process did not confirm the expected user 0 map directory')
    return dest


def seed(proof):
    # The job archives stdout as fixtures.txt even when setup aborts.
    print('verify current Maps writable directory', flush=True)
    pid = adb('shell', 'pidof', '-s', PACKAGE).decode().strip()
    dest = fixture_directory((proof / 'logcat-app-2.txt').read_text(errors='replace'), pid)
    print('stop profileable app', flush=True)
    adb('shell', 'am', 'force-stop', PACKAGE)
    for name in ('World.mwm', 'WorldCoasts.mwm'):
        local, remote = DATA / name, f'{dest}/{name}'
        print(f'hash local {name}', flush=True)
        with local.open('rb') as source:
            expected = hashlib.file_digest(source, 'sha256').hexdigest()
        print(f'push {name}', flush=True)
        adb('push', str(local), remote, timeout=90)
        print(f'verify remote {name}', flush=True)
        # Use the same ADB sync service in both directions. Keep the readback
        # outside the proof folder so large fixtures never enter CI artifacts.
        with TemporaryDirectory() as tmp:
            copy = Path(tmp) / name
            adb('pull', remote, str(copy), timeout=90)
            with copy.open('rb') as source:
                if hashlib.file_digest(source, 'sha256').hexdigest() != expected:
                    raise RuntimeError(f'Incomplete fixture transfer for {name}')
        print(f'{name} {expected}')


def task_id(dump):
    records = set(RESUMED.findall(dump))
    if len(records) != 1:
        raise ValueError(f'Expected one resumed activity, found {records}')
    component, task = records.pop()
    if component != PACKAGE + '/app.organicmaps.MwmActivity' or int(task) == 0:
        raise ValueError(f'Map did not resume: {component}, task {task}')
    return task


def check_route(proof, task, pid):
    if (proof / 'prepared-task.txt').read_text() != task:
        raise ValueError('Route entry replaced the prepared map task')
    # A failed --pid capture can leave a system-wide threadtime log instead.
    # Only count the profileable handoff marker owned by the surviving process.
    log = (proof / 'logcat-app-route-entry.txt').read_text(errors='replace')
    marker = re.compile(r'^\s*\d\d-\d\d\s+[\d:.]+\s+(\d+)\s+\d+\s+I\s+InCarRouting\s*:\s*'
                        r'(?:\(main\) )?Route plan submitted\s*$', re.MULTILINE)
    count = marker.findall(log).count(pid)
    if count != 1:
        raise ValueError(f'Expected exactly one profileable route handoff, got {count}')


def check(proof, phase, pid=None):
    dump = adb('shell', 'dumpsys', 'activity', 'activities').decode()
    (proof / f'{phase}-activities.txt').write_text(dump)
    task = task_id(dump)
    if phase == 'route-entry':
        check_route(proof, task, pid)
    if phase == 'warm' and (proof / 'baseline-task.txt').read_text() != task:
        raise ValueError('Warm re-entry replaced the map task')
    (proof / f'{phase}-task.txt').write_text(task)
    png = adb('exec-out', 'screencap', '-p')
    if not png.startswith(b'\x89PNG\r\n\x1a\n') or not png.endswith(b'IEND\xaeB\x60\x82'):
        raise ValueError('Incomplete emulator screenshot')
    (proof / f'{phase}.png').write_bytes(png)
    print(f'{phase}: MwmActivity resumed in task {task}')


if __name__ == '__main__':
    package, folder, action, *args = sys.argv[1:]
    if args and action != 'route-entry':
        raise ValueError('Only route-entry accepts a process ID')
    if action == 'seed':
        print('check CI emulator identity', flush=True)
    require_emulator(package)
    if action == 'seed':
        seed(Path(folder))
    elif action == 'route-entry' and len(args) == 1 and args[0].isdigit():
        check(Path(folder), action, args[0])
    elif action in ('prepared', 'baseline', 'warm', 'compact', 'full'):
        check(Path(folder), action)
    else:
        raise ValueError(action)

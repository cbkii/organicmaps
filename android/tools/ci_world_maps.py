"""Supply repository maps to the disposable profileable AVD and verify real task ownership."""
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from zipfile import ZipFile, ZIP_STORED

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


def seed(clean, prepared):
    # Android 11 denies shell access to app-specific storage. The second
    # profileable APK supplies the SDK's regular, seekable World resources.
    def digest(stream):
        with stream:
            return hashlib.file_digest(stream, 'sha256').hexdigest()

    def payload(apk):
        entries = {}
        for name in apk.namelist():
            if name == 'AndroidManifest.xml' or name.startswith('lib/') or name.endswith('.dex'):
                if name in entries:
                    raise RuntimeError(f'Duplicate executable entry: {name}')
                entries[name] = digest(apk.open(name))
        if not {'AndroidManifest.xml', 'classes.dex'} <= entries.keys() or not any(
                name.startswith('lib/x86_64/') and name.endswith('.so') for name in entries):
            raise RuntimeError('Missing x86_64 profileable payload')
        return entries

    with ZipFile(clean) as original, ZipFile(prepared) as offline:
        if payload(original) != payload(offline):
            raise RuntimeError('Prepared APK changed the manifest, DEX or native libraries')
        for name in ('World.mwm', 'WorldCoasts.mwm'):
            asset = 'assets/' + name
            if asset in original.namelist() or offline.namelist().count(asset) != 1:
                raise RuntimeError(f'Expected {name} only in the prepared APK')
            if offline.getinfo(asset).compress_type != ZIP_STORED:
                raise RuntimeError(f'Compressed fixture: {name}')
            expected = digest((DATA / name).open('rb'))
            if digest(offline.open(asset)) != expected:
                raise RuntimeError(f'Fixture checksum mismatch: {name}')
            print(f'{name} {expected}', flush=True)

    # PackageManager enforces signer continuity. Keep the clean-launch data.
    result = adb('install', '--no-streaming', '-r', str(prepared), timeout=120)
    if b'Success' not in result.splitlines():
        raise RuntimeError('Prepared APK install did not report success')
    print('Installed matching offline profileable APK')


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
    # Retry only observations during asynchronous AVD layout and map handoff.
    # Never repeat a launch, resize or route request.
    verify_frame = phase in ('prepared', 'compact', 'full')
    for attempt in range(4 if verify_frame else 1):
        try:
            task = snapshot(proof, phase, pid)
            if verify_frame:
                result = subprocess.run(['java', '-Djava.awt.headless=true',
                                         str(Path(__file__).with_name('CheckWorldFrame.java')),
                                         str(proof / f'{phase}.png')], timeout=15)
                if result.returncode == 2:
                    raise ValueError(f'{phase}: World land and water not visible')
                if result.returncode == 3:
                    raise ValueError(f'{phase}: bottom-right compass not visible')
                result.check_returncode()
            print(f'{phase}: MwmActivity resumed in task {task}')
            return
        except ValueError:
            if not verify_frame or attempt == 3:
                raise
            time.sleep(0.5)


def snapshot(proof, phase, pid):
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
    return task


if __name__ == '__main__':
    package, folder, action, *args = sys.argv[1:]
    require_emulator(package)
    if action == 'seed' and len(args) == 2:
        seed(Path(args[0]), Path(args[1]))
    elif action == 'route-entry' and len(args) == 1 and args[0].isdigit():
        check(Path(folder), action, args[0])
    elif not args and action in ('prepared', 'baseline', 'warm', 'compact', 'full'):
        check(Path(folder), action)
    else:
        raise ValueError(action)

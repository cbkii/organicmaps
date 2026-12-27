"""API 29/30 task identity and CI-only map fixture boundaries."""
import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('worlds', Path(__file__).resolve().parents[1] / 'ci_world_maps.py')
worlds = importlib.util.module_from_spec(spec)
spec.loader.exec_module(worlds)


def record(activity='MwmActivity', task=19):
    return f'ActivityRecord{{abc u0 {worlds.PACKAGE}/app.organicmaps.{activity} t{task}}}'


class PreparedMapSmokeTest(unittest.TestCase):
    def test_resize_waits_for_rendered_world_and_refuses_persistent_blank(self):
        from subprocess import CompletedProcess
        blank = CompletedProcess([], 2)
        good = CompletedProcess([], 0)
        with TemporaryDirectory() as tmp, patch.object(worlds.time, 'sleep'), \
                patch.object(worlds, 'snapshot') as snapshot, patch.object(worlds.subprocess, 'run') as run:
            snapshot.side_effect = [ValueError('transition'), '19', '19']
            run.side_effect = [blank, good]
            worlds.check(Path(tmp), 'compact')
            self.assertEqual(3, snapshot.call_count)
            snapshot.side_effect = None
            run.side_effect = [blank] * 4
            with self.assertRaisesRegex(ValueError, 'not visible'):
                worlds.check(Path(tmp), 'prepared')
            self.assertEqual(7, snapshot.call_count)

    def test_unique_resumed_map(self):
        self.assertEqual('19', worlds.task_id(f'  mResumedActivity: {record()}\nResumedActivity:{record()}'))
        self.assertEqual('19', worlds.task_id(f'topResumedActivity={record()}'))
        for dump in ('', 'Hist #0: ' + record(), 'mResumedActivity: ' + record('DownloadResourcesLegacyActivity'),
                     'mResumedActivity: ' + record().replace('u0', 'u10'),
                     f'ResumedActivity: {record()}\nResumedActivity: {record(task=20)}'):
            with self.subTest(dump=dump), self.assertRaises(ValueError):
                worlds.task_id(dump)

    def test_rejects_replaced_task_even_with_same_process(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'baseline-task.txt').write_text('18')
            with patch.object(worlds, 'adb', return_value=f'mResumedActivity: {record()}'.encode()):
                with self.assertRaisesRegex(ValueError, 'replaced'):
                    worlds.check(root, 'warm')

    def test_prepared_route_needs_one_handoff_from_the_original_process_and_task(self):
        marker = '01-01 00:00:00.001  1234  1234 I InCarRouting: (main) Route plan submitted\n'
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'prepared-task.txt').write_text('19')
            log = root / 'logcat-app-route-entry.txt'
            for task, text in [(20, marker), (19, ''), (19, marker * 2),
                               (19, marker.replace('1234', '5678'))]:
                log.write_text(text)
                with self.subTest(task=task, text=text), self.assertRaises(ValueError):
                    worlds.check_route(root, str(task), '1234')
            log.write_text(marker)
            worlds.check_route(root, '19', '1234')

    def test_fixture_rejects_real_device_and_release_identity(self):
        with patch.dict(worlds.os.environ, GITHUB_ACTIONS='true'), patch.object(worlds, 'adb', return_value=b'0') as run:
            with self.assertRaises(RuntimeError):
                worlds.require_emulator('app.organicmaps.incar')
            run.assert_not_called()
            with self.assertRaises(RuntimeError):
                worlds.require_emulator(worlds.PACKAGE)
            run.assert_called_once_with('shell', 'getprop', 'ro.kernel.qemu')

    def test_fixture_install_needs_matching_profileable_manifest_code_and_worlds(self):
        from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED
        with TemporaryDirectory() as tmp, patch.object(worlds, 'DATA', Path(tmp)):
            root = Path(tmp)
            clean, prepared = root / 'clean.apk', root / 'prepared.apk'
            names = ('World.mwm', 'WorldCoasts.mwm')
            for name in names:
                (root / name).write_bytes(name.encode())

            def apk(path, problem, offline):
                with ZipFile(path, 'w') as z:
                    z.writestr('AndroidManifest.xml', b'other' if problem == 'identity' else b'profileable')
                    z.writestr('classes.dex', b'other' if problem == 'code' else b'code')
                    z.writestr('lib/x86_64/liborganicmaps.so', b'other' if problem == 'native' else b'elf')
                    if offline:
                        for name in names:
                            if problem == 'missing' and name == names[-1]:
                                continue
                            z.writestr('assets/' + name, b'bad' if problem == 'corrupt' else name.encode(),
                                       ZIP_DEFLATED if problem == 'compressed' else ZIP_STORED)

            for problem in ('identity', 'code', 'native', 'missing', 'corrupt', 'compressed', 'not-clean', 'install', ''):
                apk(clean, '', problem == 'not-clean')
                apk(prepared, problem, True)
                output = b'Failure' if problem == 'install' else b'Success\n'
                with self.subTest(problem=problem), patch.object(worlds, 'adb', return_value=output) as run:
                    if problem:
                        with self.assertRaises(RuntimeError):
                            worlds.seed(clean, prepared)
                    else:
                        worlds.seed(clean, prepared)
                    if problem in ('install', ''):
                        run.assert_called_once_with('install', '--no-streaming', '-r', str(prepared), timeout=120)
                    else:
                        run.assert_not_called()

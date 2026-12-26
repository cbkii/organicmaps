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

    def test_seed_uses_app_selected_directory_and_checks_transferred_bytes(self):
        from contextlib import redirect_stdout
        from io import StringIO

        dest = f'/storage/emulated/0/Android/data/{worlds.PACKAGE}/files'
        with TemporaryDirectory() as tmp, patch.object(worlds, 'DATA', Path(tmp)):
            root = Path(tmp)
            for name in ('World.mwm', 'WorldCoasts.mwm'):
                (root / name).write_bytes(name.encode())
            for problem in ('', 'push', 'corrupt', 'wrong-user', 'stale-pid', 'ambiguous'):
                transfers = []
                def sync(*args, **kwargs):
                    if args == ('shell', 'pidof', '-s', worlds.PACKAGE):
                        return b'2384\n'
                    if args == ('shell', 'am', 'force-stop', worlds.PACKAGE):
                        return b''
                    if args[0] == 'push':
                        self.assertEqual(args[2], dest + '/' + Path(args[1]).name)
                        transfers.append(Path(args[1]).name)
                        if problem == 'push':
                            raise RuntimeError('transfer')
                        return b''
                    if args[0] == 'pull':
                        self.assertEqual(args[1], dest + '/' + transfers[-1])
                        Path(args[2]).write_bytes(b'bad' if problem == 'corrupt' else transfers[-1].encode())
                        return b''
                    self.fail(f'Unexpected shell access {args}')

                pid = 99 if problem == 'stale-pid' else 2384
                path = dest.replace('/0/', '/10/') if problem == 'wrong-user' else dest
                line = f'12-26 09:34:08.676  {pid}  {pid} I OMcore  : (main) SetWritableDir(): Writable path =  {path}/\n'
                if problem == 'ambiguous':
                    line += line.replace(path, '/data/data/other/files')
                (root / 'logcat-app-2.txt').write_text(line)
                log = StringIO()
                with self.subTest(problem=problem), patch.object(worlds, 'adb', side_effect=sync), redirect_stdout(log):
                    if problem:
                        with self.assertRaises(RuntimeError):
                            worlds.seed(root)
                        self.assertEqual(['World.mwm'] if problem in ('push', 'corrupt') else [], transfers)
                        if problem == 'push':
                            self.assertEqual('push World.mwm', log.getvalue().splitlines()[-1])
                    else:
                        worlds.seed(root)
                        self.assertEqual(['World.mwm', 'WorldCoasts.mwm'], transfers)

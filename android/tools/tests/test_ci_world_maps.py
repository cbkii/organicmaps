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

    def test_fixture_rejects_real_device_and_release_identity(self):
        with patch.dict(worlds.os.environ, GITHUB_ACTIONS='true'), patch.object(worlds, 'adb', return_value=b'0') as run:
            with self.assertRaises(RuntimeError):
                worlds.require_emulator('app.organicmaps.incar')
            run.assert_not_called()
            with self.assertRaises(RuntimeError):
                worlds.require_emulator(worlds.PACKAGE)
            run.assert_called_once_with('shell', 'getprop', 'ro.kernel.qemu')

    def test_failed_fixture_transfer_records_stage_and_stops(self):
        from contextlib import redirect_stdout
        from io import StringIO

        with TemporaryDirectory() as tmp, patch.object(worlds, 'DATA', Path(tmp)):
            (Path(tmp) / 'World.mwm').write_bytes(b'fixture')
            log = StringIO()
            with patch.object(worlds, 'adb', side_effect=[b'', b'', RuntimeError('transfer')]) as run:
                with redirect_stdout(log), self.assertRaisesRegex(RuntimeError, 'transfer'):
                    worlds.seed()
                self.assertEqual(3, run.call_count)
                self.assertEqual(['push World.mwm'], log.getvalue().splitlines()[-1:])

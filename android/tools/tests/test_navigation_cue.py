import io
from pathlib import Path
import struct
import sys
import unittest
import wave
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import verify_navigation_cue as cue


class NavigationCueTest(unittest.TestCase):
    def test_source_decodes_and_both_notes_are_audible_level(self):
        data = cue.CUE.read_bytes()
        cue.verify(data)
        with wave.open(io.BytesIO(data)) as stream:
            self.assertEqual((stream.getnchannels(), stream.getsampwidth(), stream.getframerate()), (1, 2, 44100))
            self.assertEqual(stream.getnframes(), 16758)
            samples = struct.unpack('<16758h', stream.readframes(stream.getnframes()))
        for note in (samples[:6615], samples[6615:]):
            self.assertLess(max(map(abs, note)), 16000)
            self.assertGreater(sum(x*x for x in note) / len(note), 5000 ** 2)
            self.assertEqual((note[0], note[-1]), (0, 0))

    def test_packaged_bytes_and_file_descriptor(self):
        data = cue.CUE.read_bytes()
        for copies, compressed, damaged in ((1, False, False), (0, False, False), (2, False, False),
                                            (1, True, False), (1, False, True)):
            apk = io.BytesIO()
            with zipfile.ZipFile(apk, 'w') as archive:
                for i in range(copies):
                    archive.writestr(f'res/{i}.wav', data[:-1] + b'X' if damaged else data,
                                     zipfile.ZIP_DEFLATED if compressed else zipfile.ZIP_STORED)
            if copies == 1 and not compressed and not damaged:
                cue.verify(data, apk)
            else:
                with self.assertRaises(ValueError):
                    cue.verify(data, apk)

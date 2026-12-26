"""Generate the original InCar chime and verify its raw Android resource."""
import argparse
import io
import math
from pathlib import Path
import struct
import wave
import zipfile

RAW = Path(__file__).resolve().parents[1] / 'app/src/main/res/raw'
CUE = RAW / 'in_car_tts_fallback.wav'
RATE = 44100


def chime():
    # Two ascending notes with gentle edges. PCM keeps this small cue independent
    # of vendor Vorbis decoders. No leading delay or external samples.
    pcm = bytearray()
    for hz, ms in ((660, 150), (880, 230)):
        frames = RATE * ms // 1000
        for i in range(frames):
            envelope = min(1, i / (RATE * .008), (frames - 1 - i) / (RATE * .05))
            sample = round(13000 * envelope * math.sin(2 * math.pi * hz * i / RATE))
            pcm.extend(struct.pack('<h', sample))
    out = io.BytesIO()
    with wave.open(out, 'wb') as stream:
        stream.setparams((1, 2, RATE, 0, 'NONE', 'not compressed'))
        stream.writeframes(pcm)
    return out.getvalue()


def verify(data, apk=None):
    if data != chime():
        raise ValueError('Navigation cue differs from the reference PCM waveform')
    if apk is None:
        return
    # Release builds shorten resource paths. MediaPlayer opens the resource
    # through a file descriptor, so a compressed ZIP entry is unusable.
    with zipfile.ZipFile(apk) as archive:
        matches = [entry for entry in archive.infolist()
                   if entry.filename.startswith('res/') and entry.file_size == len(data)
                   and archive.read(entry) == data]
        if len(matches) != 1 or matches[0].compress_type != zipfile.ZIP_STORED:
            raise ValueError('Expected exactly one uncompressed navigation cue in the APK')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apk', type=Path)
    parser.add_argument('--generate', action='store_true', help='Regenerate the source WAV')
    args = parser.parse_args()
    if args.generate:
        CUE.write_bytes(chime())
    verify(CUE.read_bytes(), args.apk)
    print('Navigation cue verified (380 ms, mono PCM16, 44100 Hz)')

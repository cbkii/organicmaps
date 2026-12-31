"""Losslessly re-encode customised 8-bit RGBA map sheets after palette edits.

Run with Python 3 and Pillow. Keep all source densities for the SDK and
other flavours. This matches generate_symbols.sh's optipng -f0 policy.
"""
import io
from pathlib import Path
import struct
import tempfile
import zlib

from PIL import Image

SYMBOLS = Path(__file__).resolve().parents[2] / "data/symbols"


def chunk(kind, payload):
    return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload))


def optimise(path):
    original = path.read_bytes()
    with Image.open(io.BytesIO(original)) as image:
        image.verify()
    with Image.open(io.BytesIO(original)) as image:
        if image.format != "PNG" or image.mode != "RGBA" or original[24:29] != bytes([8, 6, 0, 0, 0]):
            raise ValueError(f"Unexpected PNG format in {path}")
        if image.info.keys() - {"dpi"}:
            raise ValueError(f"Review metadata before re-encoding {path}")
        pixels = image.tobytes()
        width, height = image.size
    stride = width * 4
    rows = b"".join(b"\0" + pixels[i:i + stride] for i in range(0, len(pixels), stride))
    encoded = original[:33] + chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b"")
    if len(encoded) >= len(original):
        return 0
    with Image.open(io.BytesIO(encoded)) as check:
        check.verify()
    with Image.open(io.BytesIO(encoded)) as check:
        if check.size != (width, height) or check.mode != "RGBA" or check.tobytes() != pixels:
            raise ValueError(f"Pixels changed for {path}")
    with tempfile.TemporaryDirectory(dir=path.parent) as staging:
        candidate = Path(staging) / path.name
        candidate.write_bytes(encoded)
        candidate.chmod(path.stat().st_mode & 0o777)
        candidate.replace(path)
    return len(original) - len(encoded)


if __name__ == "__main__":
    saved = sum(optimise(SYMBOLS / density / theme / "symbols.png")
                for density in ("mdpi", "hdpi", "xhdpi", "6plus", "xxhdpi", "xxxhdpi")
                for theme in ("light", "dark"))
    print(f"Saved {saved} bytes")

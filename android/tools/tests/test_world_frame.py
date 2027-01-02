"""The emulator can start in either scheduled InCar theme."""
from pathlib import Path
import subprocess
import tempfile
import unittest


class WorldFrameTest(unittest.TestCase):
    def test_matching_palette_and_coverage(self):
        checker = Path(__file__).resolve().parents[1] / 'CheckWorldFrame.java'
        with tempfile.TemporaryDirectory() as work:
            test = Path(work) / 'Probe.java'
            test.write_text('''
import java.awt.image.BufferedImage;
class Probe {
  static void check(int water, int land, int width, boolean expected) {
    var frame = new BufferedImage(300, 150, BufferedImage.TYPE_INT_RGB);
    for (int x = 0; x < 300; x++)
      for (int y = 0; y < 150; y++)
        frame.setRGB(x, y, x < 100 + width ? water : land);
    if (CheckWorldFrame.hasMap(frame) != expected)
      throw new AssertionError(Integer.toHexString(water) + "/" + Integer.toHexString(land));
  }

  public static void main(String[] args) {
    check(0x287e99, 0x78838c, 85, true);
    check(0x163b40, 0x202124, 85, true);
    check(0x163b40, 0x78838c, 85, false);
    check(0x287e99, 0x202124, 85, false);
    check(0x163b40, 0x202124, 3, false);
    check(0x287e99, 0x78838c, 167, false);
    check(0x202124, 0x202124, 85, false);
    check(0, 0, 85, false);
    var screen = new BufferedImage(480, 240, BufferedImage.TYPE_INT_RGB);
    for (int x = 0; x < 480; x++)
      for (int y = 0; y < 240; y++)
        screen.setRGB(x, y, x < 40 && y < 40 ? 0xff5349 : 0x19232f);
    if (CheckWorldFrame.hasCompass(screen))
      throw new AssertionError("Top-left needle must not pass");
    for (int x = 440; x < 450; x++)
      for (int y = 200; y < 210; y++)
        screen.setRGB(x, y, 0xff5349);
    if (!CheckWorldFrame.hasCompass(screen))
      throw new AssertionError("Bottom-right compass missing");
    if (CheckWorldFrame.hasMap(screen))
      throw new AssertionError("Compass alone does not prove map rendering");
  }
}
''')
            subprocess.run(['java', '-m', 'jdk.compiler/com.sun.tools.javac.Main', '--release', '17',
                            '-d', work, str(checker), str(test)], check=True, timeout=30)
            subprocess.run(['java', '-Djava.awt.headless=true', '-cp', work, 'Probe'],
                           check=True, timeout=15)

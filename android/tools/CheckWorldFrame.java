import java.awt.image.BufferedImage;
import java.io.File;
import javax.imageio.ImageIO;

// Only for the fixed API 29/30 emulator, seeded World map and default camera.
// A resumed Activity, status icons and floating controls can surround a blank surface.
class CheckWorldFrame
{
  public static void main(String[] args) throws Exception
  {
    BufferedImage frame = ImageIO.read(new File(args[0]));
    if (frame == null)
      throw new IllegalArgumentException("Invalid screenshot");
    int sea = 0, land = 0, samples = 0;
    for (int y = frame.getHeight() / 10; y < frame.getHeight() * 9 / 10; ++y)
    {
      for (int x = frame.getWidth() / 3; x < frame.getWidth() * 9 / 10; ++x)
      {
        int pixel = frame.getRGB(x, y);
        if (near(pixel, 116, 202, 210))
          ++sea;
        if (near(pixel, 120, 131, 140))
          ++land;
        ++samples;
      }
    }
    if (samples == 0 || sea * 50 < samples || land * 50 < samples)
      System.exit(2);
  }

  private static boolean near(int pixel, int red, int green, int blue)
  {
    return Math.abs(((pixel >> 16) & 255) - red) <= 6 && Math.abs(((pixel >> 8) & 255) - green) <= 6
 && Math.abs((pixel & 255) - blue) <= 6;
  }
}

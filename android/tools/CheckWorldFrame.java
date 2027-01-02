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
    if (!hasMap(frame))
      System.exit(2);
    if (!hasCompass(frame))
      System.exit(3);
  }

  // The fixed emulator uses the left dock. Look for the compass face and red needle together
  // in the bottom-right quadrant, allowing for system insets and the compact display override.
  static boolean hasCompass(BufferedImage frame)
  {
    int face = 0, needle = 0;
    for (int y = frame.getHeight() / 2; y < frame.getHeight(); ++y)
    {
      for (int x = frame.getWidth() / 2; x < frame.getWidth(); ++x)
      {
        int pixel = frame.getRGB(x, y);
        if (near(pixel, 25, 35, 47))
          ++face;
        if (near(pixel, 255, 83, 73))
          ++needle;
      }
    }
    return face >= 64 && needle >= 12;
  }

  static boolean hasMap(BufferedImage frame)
  {
    // Match water and background from the same data/styles/in_car palette.
    int daySea = 0, dayLand = 0, nightSea = 0, nightLand = 0, samples = 0;
    for (int y = frame.getHeight() / 10; y < frame.getHeight() * 9 / 10; ++y)
    {
      for (int x = frame.getWidth() / 3; x < frame.getWidth() * 9 / 10; ++x)
      {
        int pixel = frame.getRGB(x, y);
        if (near(pixel, 40, 126, 153))
          ++daySea;
        if (near(pixel, 120, 131, 140))
          ++dayLand;
        if (near(pixel, 22, 59, 64))
          ++nightSea;
        if (near(pixel, 32, 33, 36))
          ++nightLand;
        ++samples;
      }
    }
    final boolean day = daySea * 50 >= samples && dayLand * 50 >= samples;
    final boolean night = nightSea * 50 >= samples && nightLand * 50 >= samples;
    return samples > 0 && (day || night);
  }

  private static boolean near(int pixel, int red, int green, int blue)
  {
    return Math.abs(((pixel >> 16) & 255) - red) <= 6 && Math.abs(((pixel >> 8) & 255) - green) <= 6
 && Math.abs((pixel & 255) - blue) <= 6;
  }
}

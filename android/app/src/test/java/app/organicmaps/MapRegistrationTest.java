package app.organicmaps;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import app.organicmaps.incar.InCarStartupHandoff;
import org.junit.Test;

public class MapRegistrationTest
{
  @Test
  public void destroyedSplashIsNotRetainedAndReplacementStillWaits()
  {
    final MapRegistration registration = new MapRegistration();
    final Runnable destroyed = () ->
    {
      throw new AssertionError("stale owner");
    };
    assertTrue(registration.await(destroyed));
    final InCarStartupHandoff current = new InCarStartupHandoff();
    current.onResume();
    assertTrue(current.beginInitialization());
    assertTrue(registration.await(current::onCoreReady));
    registration.remove(destroyed);
    assertFalse(current.claimHandoff());
    current.onPause();
    registration.complete();
    assertFalse(current.claimHandoff());
    current.onResume();
    assertTrue(current.claimHandoff());
    assertFalse(current.claimHandoff());
  }

  @Test
  public void carInitializationHasNoUiAndWarmHandoffIsSynchronous()
  {
    final MapRegistration registration = new MapRegistration();
    assertTrue(registration.await(null));
    final int[] calls = {0};
    final Runnable callback = () -> ++calls[0];
    assertTrue(registration.await(callback));
    assertTrue(registration.await(callback));
    assertEquals(0, calls[0]);
    registration.complete();
    registration.complete();
    assertTrue(registration.isReady());
    assertFalse(registration.await(callback));
    assertEquals(1, calls[0]);
  }
}

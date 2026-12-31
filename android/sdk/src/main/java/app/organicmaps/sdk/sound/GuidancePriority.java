package app.organicmaps.sdk.sound;

import android.content.Context;
import android.content.Intent;
import android.os.SystemClock;
import androidx.annotation.NonNull;
import app.organicmaps.sdk.util.concurrency.UiThread;
import app.organicmaps.sdk.util.log.Logger;

/**
 * InCar-only, after transient focus admission. The already running music player enforces
 * the sender's signature permission and expires each signal after 2400 ms. No commands,
 * text, coordinates, audio or persistent state. Native focus works without a receiver.
 */
final class GuidancePriority implements Runnable
{
  private static final String TAG = "GuidancePriority";
  private static final GuidancePriority[] sOwners = new GuidancePriority[2];

  private final Context mContext;
  private final int mChannel;
  private long mDeadline;

  GuidancePriority(@NonNull Context context, boolean cue)
  {
    mContext = context.getApplicationContext();
    mChannel = cue ? 1 : 0;
  }

  void start()
  {
    synchronized (sOwners)
    {
      final GuidancePriority previous = sOwners[mChannel];
      if (previous != null)
        UiThread.cancelDelayedTasks(previous);
      sOwners[mChannel] = this;
      // Hard bound even if a vendor engine never completes or reports busy forever.
      mDeadline = SystemClock.elapsedRealtime() + 45000L;
      Logger.i(TAG, "Focus admitted " + mChannel);
      run();
    }
  }

  @Override
  public void run()
  {
    synchronized (sOwners)
    {
      if (sOwners[mChannel] != this)
        return;
      if (SystemClock.elapsedRealtime() >= mDeadline)
      {
        stop();
        return;
      }
      send(true);
      UiThread.runLater(this, 1000L);
    }
  }

  void stop()
  {
    synchronized (sOwners)
    {
      if (sOwners[mChannel] != this)
        return;
      sOwners[mChannel] = null;
      UiThread.cancelDelayedTasks(this);
      send(false);
      Logger.i(TAG, "Focus ended " + mChannel);
    }
  }

  private void send(boolean active)
  {
    try
    {
      mContext.sendBroadcast(new Intent("app.organicmaps.incar.GUIDANCE_V1")
                                 .setPackage("com.tw.media")
                                 .addFlags(Intent.FLAG_RECEIVER_REGISTERED_ONLY | Intent.FLAG_RECEIVER_FOREGROUND)
                                 .putExtra("channel", mChannel)
                                 .putExtra("active", active ? 1 : 0)
                                 .putExtra("stamp", SystemClock.elapsedRealtimeNanos()));
    }
    catch (RuntimeException e)
    {
      Logger.w(TAG, "Using platform audio focus only", e);
    }
  }
}

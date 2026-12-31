package app.organicmaps.sdk.sound;

import android.content.Context;
import android.media.AudioAttributes;
import android.media.AudioDeviceInfo;
import android.media.AudioManager;
import androidx.annotation.NonNull;
import androidx.annotation.RequiresApi;
import androidx.media.AudioAttributesCompat;
import androidx.media.AudioFocusRequestCompat;
import androidx.media.AudioManagerCompat;
import app.organicmaps.sdk.util.Config;
import app.organicmaps.sdk.util.log.Logger;

final class AudioFocusManager
{
  public interface OnAudioFocusLost
  {
    void onAudioFocusLost();
  }

  // Keep in sync with audioAttributesCompat in the constructor below.
  public static final AudioAttributes AUDIO_ATTRIBUTES =
      new AudioAttributes.Builder()
          .setUsage(AudioAttributes.USAGE_ASSISTANCE_NAVIGATION_GUIDANCE)
          .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
          .build();

  private static final String TAG = AudioFocusManager.class.getSimpleName();

  @NonNull
  private final AudioManager mAudioManager;
  @NonNull
  private final OnAudioFocusLost mOnAudioFocusLost;
  @NonNull
  private final AudioFocusRequestCompat mAudioFocusRequest;
  private final boolean mManageAudioMode;
  private final GuidancePriority mPriority;

  public AudioFocusManager(@NonNull Context context, @NonNull OnAudioFocusLost onAudioFocusLost)
  {
    this(context, onAudioFocusLost, false);
  }

  AudioFocusManager(@NonNull Context context, @NonNull OnAudioFocusLost onAudioFocusLost, boolean cue)
  {
    mPriority = Config.isInCar() ? new GuidancePriority(context, cue) : null;
    mAudioManager = (AudioManager) context.getSystemService(Context.AUDIO_SERVICE);
    mOnAudioFocusLost = onAudioFocusLost;
    // The direct-display in-car build is an ordinary app, not the platform-wide telephony/audio owner.
    // Keep navigation focus/attributes but leave global AudioManager mode under the head unit's authority.
    mManageAudioMode = !Config.getApplicationId().contains(".incar");
    // Keep in sync with AUDIO_ATTRIBUTES above.
    final AudioAttributesCompat audioAttributesCompat =
        new AudioAttributesCompat.Builder()
            .setUsage(AudioAttributesCompat.USAGE_ASSISTANCE_NAVIGATION_GUIDANCE)
            .setContentType(AudioAttributesCompat.CONTENT_TYPE_SPEECH)
            .build();
    mAudioFocusRequest = new AudioFocusRequestCompat.Builder(AudioManagerCompat.AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK)
                             .setAudioAttributes(audioAttributesCompat)
                             .setOnAudioFocusChangeListener(this::onAudioFocusChange)
                             .build();
  }

  public synchronized boolean requestAudioFocus()
  {
    final int result;
    try
    {
      result = AudioManagerCompat.requestAudioFocus(mAudioManager, mAudioFocusRequest);
    }
    catch (RuntimeException e)
    {
      if (mPriority != null)
        mPriority.stop();
      throw e;
    }
    if (result != AudioManager.AUDIOFOCUS_REQUEST_GRANTED)
    {
      if (mPriority != null)
        mPriority.stop();
      Logger.w(TAG, "Audio focus request failed");
      return false;
    }

    if (mPriority != null)
      mPriority.start();
    if (!mManageAudioMode)
      return true;

    if (isBluetoothScoDeviceUsed())
    {
      Logger.d(TAG, "Bluetooth SCO device is used for audio output");
      mAudioManager.setMode(AudioManager.MODE_IN_COMMUNICATION);
    }
    else
      mAudioManager.setMode(AudioManager.MODE_NORMAL);
    return true;
  }

  public synchronized void releaseAudioFocus()
  {
    if (mPriority != null)
      mPriority.stop();
    AudioManagerCompat.abandonAudioFocusRequest(mAudioManager, mAudioFocusRequest);
    if (mManageAudioMode)
      mAudioManager.setMode(AudioManager.MODE_NORMAL);
  }

  public boolean isMusicActive()
  {
    try
    {
      return mAudioManager.isMusicActive();
    }
    catch (RuntimeException e)
    {
      Logger.w(TAG, "Music state unavailable", e);
      return mPriority != null;
    }
  }

  public boolean isBluetoothScoDeviceUsed()
  {
    if (!mAudioManager.isBluetoothScoAvailableOffCall())
      return false;

    return android.os.Build.VERSION.SDK_INT >= 31 ? ImplApi31.isBluetoothScoOn(mAudioManager)
                                                  : mAudioManager.isBluetoothScoOn();
  }

  private void onAudioFocusChange(int focusChange)
  {
    Logger.i(TAG, "Audio focus change: " + focusChange);
    if (focusChange == AudioManager.AUDIOFOCUS_LOSS || focusChange == AudioManager.AUDIOFOCUS_LOSS_TRANSIENT)
    {
      synchronized (this)
      {
        if (mPriority != null)
          mPriority.stop();
      }
      // The listener can stop TTS under its own playback lock.
      mOnAudioFocusLost.onAudioFocusLost();
    }
    // Continue playing (potentially important) voice command on AUDIOFOCUS_LOSS_TRANSIENT_CAN_DUCK.
  }

  @RequiresApi(31)
  private static class ImplApi31
  {
    private static boolean isBluetoothScoOn(@NonNull AudioManager audioManager)
    {
      final AudioDeviceInfo device = audioManager.getCommunicationDevice();
      return device != null && device.getType() == AudioDeviceInfo.TYPE_BLUETOOTH_SCO;
    }
  }
}

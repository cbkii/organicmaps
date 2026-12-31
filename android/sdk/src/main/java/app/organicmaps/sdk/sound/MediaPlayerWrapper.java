package app.organicmaps.sdk.sound;

import android.content.Context;
import android.content.res.AssetFileDescriptor;
import android.media.MediaPlayer;
import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.annotation.RawRes;
import app.organicmaps.sdk.util.Config;
import app.organicmaps.sdk.util.concurrency.UiThread;
import app.organicmaps.sdk.util.log.Logger;
import java.io.File;
import java.io.IOException;
import java.util.ArrayDeque;
import java.util.List;

public class MediaPlayerWrapper
{
  private static final String TAG = MediaPlayerWrapper.class.getSimpleName();

  @NonNull
  private final Context mContext;
  @NonNull
  private final MediaPlayer mPlayer;
  @NonNull
  private final ArrayDeque<File> mQueuedFiles = new ArrayDeque<>();

  @Nullable
  private final AudioFocusManager mCueFocus;
  private boolean mHasFocus;
  // The fade belongs to the focus request, even if the decoder is replaced mid-fade.
  private boolean mWaitingForDuck;
  private int mFadeGeneration;
  private boolean mIsInitialized;
  private boolean mIsPreparing;
  private String mStreamKey;
  private String mSequenceKey;
  private int mGeneration;
  @Nullable
  private Runnable mFirstClipFailure;

  public MediaPlayerWrapper(@NonNull Context context)
  {
    if (android.os.Build.VERSION.SDK_INT >= 30)
      mContext = context.createAttributionContext("media_playback");
    else
      mContext = context;
    mPlayer = new MediaPlayer();
    mCueFocus = Config.isInCar() ? new AudioFocusManager(mContext, this::stop, true) : null;
  }

  // Navigation owns only one cue player. On natural arrival its application
  // context may outlive the service until the accepted sequence ends. A new
  // route, loss of focus or a missing platform callback retires that player.
  @Nullable
  private static Runnable sCancelArrival;
  @Nullable
  private Runnable mReleaseAfterCue;

  public static void cancelArrival()
  {
    if (sCancelArrival != null)
      sCancelArrival.run();
  }

  public void finishArrival()
  {
    mFirstClipFailure = null;
    if (!mIsPreparing && !mIsInitialized)
    {
      release();
      return;
    }
    if (mReleaseAfterCue != null)
      return;
    cancelArrival();
    mReleaseAfterCue = () ->
    {
      if (mReleaseAfterCue != null)
        release();
    };
    sCancelArrival = mReleaseAfterCue;
    // The bundled arrival clip lasts about two seconds. This is a leak guard
    // for a missing decoder callback, never a delay before service teardown.
    UiThread.runLater(mReleaseAfterCue, 10000L);
  }

  public void release()
  {
    if (mReleaseAfterCue != null)
    {
      UiThread.cancelDelayedTasks(mReleaseAfterCue);
      if (sCancelArrival == mReleaseAfterCue)
        sCancelArrival = null;
      mReleaseAfterCue = null;
    }
    stop();
    mPlayer.release();
  }

  public boolean playback(@RawRes int streamResId)
  {
    clearSequence();
    final String key = "res:" + streamResId;
    if (isActive(key))
    {
      startIfPrepared();
      return true;
    }
    return initialize(streamResId, key);
  }

  public boolean playback(@NonNull File file)
  {
    clearSequence();
    final String key = fileKey(file);
    if (isActive(key))
    {
      startIfPrepared();
      return true;
    }
    return initialize(file, key);
  }

  public boolean playback(@NonNull List<File> files)
  {
    return playback(files, null);
  }

  /** Only an asynchronous decoder failure before the first start is eligible for a backup cue. */
  public boolean playback(@NonNull List<File> files, @Nullable Runnable onFirstClipFailure)
  {
    if (files.isEmpty())
      return false;

    final String sequenceKey = sequenceKey(files);
    if (sequenceKey.equals(mSequenceKey) && (mIsPreparing || mIsInitialized))
      return true;

    mQueuedFiles.clear();
    mQueuedFiles.addAll(files);
    mSequenceKey = sequenceKey;
    mFirstClipFailure = onFirstClipFailure;
    return playNextQueuedFile();
  }

  public boolean hasActiveCue(@RawRes int streamResId)
  {
    return mStreamKey != null && isActive("res:" + streamResId);
  }

  public void stop()
  {
    if (!mIsPreparing && !mIsInitialized)
      return;
    // Retire the listeners before reset. MediaPlayer.stop() is invalid during prepareAsync().
    ++mGeneration;
    try
    {
      mPlayer.reset();
    }
    catch (IllegalStateException e)
    {
      Logger.w(TAG, "Cannot reset navigation cue", e);
    }
    finally
    {
      finishPlayback();
    }
  }

  private boolean initialize(@RawRes int streamResId, @NonNull String key)
  {
    resetForInitialization();
    try (final AssetFileDescriptor afd = mContext.getResources().openRawResourceFd(streamResId))
    {
      if (afd == null)
      {
        finishPlayback();
        return false;
      }
      mPlayer.setDataSource(afd.getFileDescriptor(), afd.getStartOffset(), afd.getLength());
      return prepareAsync(key);
    }
    catch (IllegalStateException e)
    {
      Logger.w(TAG, "MediaPlayer illegal state while initializing", e);
    }
    catch (IllegalArgumentException e)
    {
      Logger.w(TAG, "AssetFileDescriptor is not a valid FileDescriptor", e);
    }
    catch (IOException e)
    {
      Logger.w(TAG, "AssetFileDescriptor cannot be read", e);
    }
    finishPlayback();
    return false;
  }

  private boolean initialize(@NonNull File file, @NonNull String key)
  {
    resetForInitialization();
    try
    {
      mPlayer.setDataSource(file.getAbsolutePath());
      return prepareAsync(key);
    }
    catch (IllegalStateException e)
    {
      Logger.w(TAG, "MediaPlayer illegal state while initializing file", e);
    }
    catch (IllegalArgumentException e)
    {
      Logger.w(TAG, "Offline navigation clip path is invalid", e);
    }
    catch (IOException e)
    {
      Logger.w(TAG, "Offline navigation clip cannot be read", e);
    }
    finishPlayback();
    return false;
  }

  private boolean playNextQueuedFile()
  {
    final File next = mQueuedFiles.pollFirst();
    if (next == null)
    {
      clearSequence();
      return false;
    }

    if (initialize(next, fileKey(next)))
      return true;

    clearSequence();
    return false;
  }

  private void resetForInitialization()
  {
    clearPlaybackState();
    mPlayer.reset();
    final int generation = mGeneration;
    mPlayer.setAudioAttributes(AudioFocusManager.AUDIO_ATTRIBUTES);
    mPlayer.setOnPreparedListener(player -> {
      if (generation == mGeneration)
        onPrepared(player);
    });
    mPlayer.setOnCompletionListener(player -> {
      if (generation == mGeneration)
        onCompletion(player);
    });
    mPlayer.setOnErrorListener((player, what, extra) -> generation != mGeneration || onError(player, what, extra));
  }

  private boolean prepareAsync(@NonNull String key)
  {
    mStreamKey = key;
    mIsPreparing = true;
    mPlayer.prepareAsync();
    return true;
  }

  private boolean isActive(@NonNull String key)
  {
    return key.equals(mStreamKey) && (mIsPreparing || mIsInitialized);
  }

  private void startIfPrepared()
  {
    if (!mIsInitialized || mWaitingForDuck)
      return;
    try
    {
      if (mPlayer.isPlaying())
        return;
      // Hold one transient navigation request across a multi-clip instruction.
      // Never start a cue on denial, or resume it automatically after loss.
      if (mCueFocus != null && !mHasFocus)
      {
        mHasFocus = mCueFocus.requestAudioFocus();
        if (!mHasFocus)
        {
          finishPlayback();
          return;
        }
        if (mCueFocus.isMusicActive())
        {
          final int fade = ++mFadeGeneration;
          mWaitingForDuck = true;
          UiThread.runLater(() -> {
            if (fade == mFadeGeneration && mHasFocus)
            {
              mWaitingForDuck = false;
              startIfPrepared();
            }
          }, 150L);
          return;
        }
      }
      if (mCueFocus != null)
      {
        final float level = Config.TTS.getVolume();
        mPlayer.setVolume(level, level);
      }
      mPlayer.start();
      mFirstClipFailure = null;
      if (mCueFocus != null)
        Logger.i(TAG, "Navigation cue started");
    }
    catch (RuntimeException e)
    {
      Logger.w(TAG, "Cannot start navigation cue", e);
      if (mHasFocus)
        onDecodeFailure();
      else
        finishPlayback();
    }
  }

  private void onPrepared(@NonNull MediaPlayer unused)
  {
    if (!mIsPreparing)
      return;
    mIsPreparing = false;
    mIsInitialized = true;
    startIfPrepared();
  }

  private void onCompletion(@NonNull MediaPlayer unused)
  {
    if (mCueFocus != null)
      Logger.i(TAG, "Navigation cue completed");
    clearPlaybackState();
    if (mSequenceKey != null && playNextQueuedFile())
      return;
    finishPlayback();
  }

  private boolean onError(@NonNull MediaPlayer unused, int what, int extra)
  {
    Logger.w(TAG, "MediaPlayer playback error: what=" + what + ", extra=" + extra);
    onDecodeFailure();
    return true;
  }

  private void onDecodeFailure()
  {
    final Runnable failure = mFirstClipFailure;
    finishPlayback();
    if (failure != null)
      failure.run();
  }

  private void finishPlayback()
  {
    ++mFadeGeneration;
    mWaitingForDuck = false;
    clearPlaybackState();
    clearSequence();
    if (mCueFocus != null && mHasFocus)
    {
      mHasFocus = false;
      try
      {
        mCueFocus.releaseAudioFocus();
      }
      catch (RuntimeException e)
      {
        Logger.w(TAG, "Cannot release navigation cue focus", e);
      }
    }
    if (mReleaseAfterCue != null)
      release();
  }

  private void clearPlaybackState()
  {
    ++mGeneration;
    mIsInitialized = false;
    mIsPreparing = false;
    mStreamKey = null;
  }

  private void clearSequence()
  {
    mQueuedFiles.clear();
    mSequenceKey = null;
    mFirstClipFailure = null;
  }

  @NonNull
  private static String fileKey(@NonNull File file)
  {
    return "file:" + file.getAbsolutePath();
  }

  @NonNull
  private static String sequenceKey(@NonNull List<File> files)
  {
    final StringBuilder key = new StringBuilder("sequence:");
    for (File file : files)
      key.append(file.getAbsolutePath()).append('\n');
    return key.toString();
  }
}

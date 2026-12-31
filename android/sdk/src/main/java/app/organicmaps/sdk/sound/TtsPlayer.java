package app.organicmaps.sdk.sound;

import android.content.Context;
import android.database.ContentObserver;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.provider.Settings;
import android.speech.tts.TextToSpeech;
import android.speech.tts.UtteranceProgressListener;
import android.text.TextUtils;
import android.util.Pair;
import androidx.annotation.MainThread;
import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import app.organicmaps.sdk.util.Config;
import app.organicmaps.sdk.util.concurrency.ThreadPool;
import app.organicmaps.sdk.util.concurrency.UiThread;
import app.organicmaps.sdk.util.log.Logger;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.function.BooleanSupplier;
import java.util.function.Consumer;

/**
 * {@code TtsPlayer} class manages available TTS voice languages.
 * Single TTS language is described by {@link LanguageData} item.
 * <p>
 * We support a set of languages listed in {@code libs/platform/languages.hpp} and passed to Java by
 * {@link #nativeGetSupportedLanguages()}.
 * During loading each item in this list is marked as {@code downloaded} or {@code not downloaded},
 * unsupported voices are excluded.
 * <p>
 * At startup we check whether currently selected language is in our list of supported voices and its data is
 * downloaded. If not, we check system default locale. If failed, the same check is made for English language. Finally,
 * if mentioned checks fail the user must select a downloaded voice in settings. InCar preserves the voice preference
 * across temporary failures. A system with no supported languages cannot provide spoken instructions.
 */
public enum TtsPlayer
{
  INSTANCE;

  private static final String TAG = TtsPlayer.class.getSimpleName();
  private static final Locale DEFAULT_LOCALE = Locale.US;
  private static final float SPEECH_RATE = 1.0f;
  private static final long INIT_TIMEOUT_MS = 5000L;
  private static final int TTS_SPEAK_DELAY_MILLIS = 50;
  private static final String TTS_SILENT_UTTERANCE_ID = "SILENT_DELAY";

  @Nullable
  private static List<Pair<String, String>> sSupportedLanguages = null;

  public static Runnable sOnReloadCallback = null;

  private static final CopyOnWriteArrayList<Runnable> sStateChangedListeners = new CopyOnWriteArrayList<>();

  private ContentObserver mTtsEngineObserver;
  private TextToSpeech mTts;
  // Serializes playback-epoch transitions with completion accounting and audio-focus release. Without this boundary,
  // a late old-engine callback can pass a generation check immediately before a new queue starts and then mutate the
  // replacement queue or abandon its newly acquired focus.
  private final Object mPlaybackLock = new Object();
  // Only route prompts can request an error cue. A single completed part cancels it.
  @Nullable
  private Runnable mSpeechFailure;
  private long mSpeechStartMs;
  // Guarded by mPlaybackLock. Track only opaque IDs, never route text. Every part has one terminal callback.
  private final List<String> mPendingUtterances = new ArrayList<>();
  private enum Completion
  {
    DONE,
    ERROR,
    STOPPED
  }

  // Invalidates callbacks belonging to an old queue or a replaced/shut-down engine. Android TTS callbacks can arrive
  // after stop()/shutdown(), so queue size and audio-focus state must never be shared with a later playback epoch.
  private final AtomicInteger mUtteranceGeneration = new AtomicInteger(0);
  private final UtteranceProgressListener mUtteranceProgressListener = new UtteranceProgressListener() {
    @Override
    public void onStart(@NonNull String utteranceId)
    {
      if (!isUtteranceForGeneration(utteranceId, mUtteranceGeneration.get()))
        return;
      Logger.i(TAG, "Voice started " + utteranceId);
    }

    @Override
    public void onDone(@NonNull String utteranceId)
    {
      handleStop(utteranceId, Completion.DONE);
    }

    @Override
    public void onStop(@NonNull String utteranceId, boolean interrupted)
    {
      handleStop(utteranceId, Completion.STOPPED);
    }

    @Override
    @SuppressWarnings("deprecated") // abstract method must be implemented
    public void onError(@NonNull String utteranceId)
    {
      handleError(utteranceId, -1);
    }

    @Override
    public void onError(@NonNull String utteranceId, int errorCode)
    {
      handleError(utteranceId, errorCode);
    }

    private void handleError(@NonNull String utteranceId, int errorCode)
    {
      if (!isUtteranceForGeneration(utteranceId, mUtteranceGeneration.get()))
        return;
      Logger.w(TAG, "TTS Utterance error: " + utteranceId + ", code: " + errorCode);
      handleStop(utteranceId, Completion.ERROR);
    }
  };

  private void handleStop(@NonNull String utteranceId, @NonNull Completion completion)
  {
    synchronized (mPlaybackLock)
    {
      // A duplicate or stale callback cannot finish another part or release its focus.
      if (!mPendingUtterances.remove(utteranceId))
        return;
      if (completion != Completion.ERROR)
      {
        // Flushed or interrupted speech must never trigger an error tone.
        mSpeechFailure = null;
        Logger.i(TAG, (completion == Completion.DONE ? "Voice finished " : "Voice stopped ") + utteranceId);
      }
      if (mPendingUtterances.isEmpty())
      {
        finishVoiceTestLocked(completion);
        // Keep the failure until delivery. A synchronous onError can be followed by a throw
        // from the same speak() call, which invalidates the original delivery during shutdown.
        final Runnable failure = mSpeechFailure;
        // Release while holding the same lock used to begin a replacement playback epoch. This guarantees an old
        // completion cannot abandon audio focus after a new queue has already requested it.
        releaseAudioFocusSafely();
        if (failure != null)
          postSpeechFailure(failure, mUtteranceGeneration.get(), mSpeechStartMs);
      }
    }
  }

  private boolean mInitializing;
  private long mInitStartedMs;
  @Nullable
  private Runnable mNavigationPreparation;
  // Bumped on every initialize() start; the captured value lets the init callback
  // detect that it belongs to a TextToSpeech we've already shutdown and bail out.
  private int mInitGeneration;
  private boolean mReloadTriggered = false;
  private AudioFocusManager mAudioFocusManager;

  private final Bundle mParams = new Bundle();

  @Nullable
  private Context mContext;

  // Lockdown reasons: init ERROR, no OM-supported languages, engine IllegalArgumentException.
  // Reset on ContentObserver.onChange so a switched engine can re-initialize.
  private boolean mUnavailable;
  // Engine is ready and a downloaded, OM-supported voice language is selected.
  // Reflects the result of the latest refreshLanguages() pass.
  private boolean mHasUsableLanguage;

  public enum State
  {
    INITIALIZING,
    UNAVAILABLE,
    NEEDS_LANGUAGE,
    READY_ON,
    READY_OFF;

    public boolean isReady()
    {
      return this == READY_ON || this == READY_OFF;
    }
  }

  TtsPlayer() {}

  @NonNull
  static String makeUtteranceId(int generation, @NonNull String id)
  {
    return generation + ":" + id;
  }

  static boolean isUtteranceForGeneration(@NonNull String utteranceId, int generation)
  {
    return utteranceId.startsWith(generation + ":");
  }

  private static @Nullable LanguageData findSupportedLanguage(String internalCode, List<LanguageData> langs)
  {
    if (TextUtils.isEmpty(internalCode))
      return null;

    for (LanguageData lang : langs)
      if (lang.matchesInternalCode(internalCode))
        return lang;

    return null;
  }

  private static @Nullable LanguageData findSupportedLanguage(Locale locale, List<LanguageData> langs)
  {
    if (locale == null)
      return null;

    for (LanguageData lang : langs)
      if (lang.matchesLocale(locale))
        return lang;

    return null;
  }

  private boolean setLanguageInternal(@NonNull LanguageData lang)
  {
    final TextToSpeech tts = mTts;
    if (tts == null)
      return false;

    final int generation = mInitGeneration;
    try
    {
      final int status = tts.setLanguage(lang.locale);
      if (status < TextToSpeech.LANG_AVAILABLE)
      {
        Logger.w(TAG, "Failed to set TTS language " + lang.locale + ", status=" + status);
        return false;
      }

      nativeSetTurnNotificationsLocale(lang.internalCode);
      Config.TTS.setLanguage(lang.internalCode);
      return true;
    }
    catch (RuntimeException e)
    {
      failClosedForEngine(generation, "setting language", e, null);
      return false;
    }
  }

  public boolean setLanguage(LanguageData lang)
  {
    return (lang != null && setLanguageInternal(lang));
  }

  private static @Nullable LanguageData getDefaultLanguage(List<LanguageData> langs)
  {
    LanguageData res;

    Locale defLocale = Locale.getDefault();
    if (defLocale != null)
    {
      res = findSupportedLanguage(defLocale, langs);
      if (res != null && res.downloaded)
        return res;
    }

    res = findSupportedLanguage(DEFAULT_LOCALE, langs);
    if (res != null && res.downloaded)
      return res;

    return null;
  }

  public static @Nullable LanguageData getSelectedLanguage(List<LanguageData> langs)
  {
    return findSupportedLanguage(Config.TTS.getLanguage(), langs);
  }

  private void lockDown()
  {
    mUnavailable = true;
    // Engine failure is not an operator mute. Keep InCar fallback events
    // available even when the first bind failed during boot.
    if (Config.isInCar())
      updateTurnNotifications(false);
    else
      setEnabled(false);
  }

  private long remainingInitMs()
  {
    return INIT_TIMEOUT_MS - (SystemClock.elapsedRealtime() - mInitStartedMs);
  }

  /** Give a failed boot engine time to recover while the route is being planned. */
  public void prepareForRoutePlanning(@NonNull Context context)
  {
    if (Config.isInCar() && (mUnavailable || (mInitializing && remainingInitMs() <= 0)) && Config.TTS.isEnabled())
      prepareForNavigation(context);
  }

  /**
   * A route can inherit a boot bind that has not yet reported its result. Give that bind the
   * remainder of its original timeout. Only a failed or hung inherited bind gets one replacement.
   * No directions are saved or replayed, and a route's own bind never schedules another attempt.
   */
  public void prepareForActiveNavigation(@NonNull Context context, @NonNull BooleanSupplier routeActive)
  {
    if (!Config.isInCar())
      return;
    cancelNavigationPreparation();
    final int generation = mInitGeneration;
    prepareForNavigation(context);
    if (!mInitializing || generation != mInitGeneration || !Config.TTS.isEnabled())
      return;

    final Context app = context.getApplicationContext();
    mNavigationPreparation = new Runnable() {
      @Override
      public void run()
      {
        if (mNavigationPreparation != this || (mInitializing && remainingInitMs() > 0))
          return;

        cancelNavigationPreparation();
        if ((mInitializing || mUnavailable) && routeActive.getAsBoolean() && Config.TTS.isEnabled())
        {
          Logger.i(TAG, mInitializing ? "Navigation voice bind timeout" : "Navigation voice bind failed");
          prepareForNavigation(app);
        }
      }
    };
    addStateChangedListener(mNavigationPreparation);
    UiThread.runLater(mNavigationPreparation, Math.max(0L, remainingInitMs()));
  }

  public void cancelNavigationPreparation()
  {
    if (mNavigationPreparation == null)
      return;
    removeStateChangedListener(mNavigationPreparation);
    UiThread.cancelDelayedTasks(mNavigationPreparation);
    mNavigationPreparation = null;
  }

  /** Retry a stale bind at foreground navigation admission or on opening voice settings. */
  public void prepareForNavigation(@NonNull Context context)
  {
    if (!Config.isInCar() || isReady())
      return;

    updateTurnNotifications(false);
    // Let a recent bind finish. Replace a failed or stale boot attempt once,
    // never on GPS ticks. Do not override an explicit voice preference.
    if (mInitializing && remainingInitMs() > 0)
      return;

    ++mInitGeneration;
    shutdownTts();
    mInitializing = false;
    mUnavailable = false;
    mHasUsableLanguage = false;
    initialize(context.getApplicationContext());
  }

  public void initialize(@NonNull Context context)
  {
    mContext = context;

    if (mTts != null || mInitializing || mUnavailable)
      return;

    cancelNavigationPreparation();
    ensureEngineObserver(context);
    mInitializing = true;
    mInitStartedMs = SystemClock.elapsedRealtime();
    final int generation = ++mInitGeneration;

    try
    {
      // Some engines can call OnInitListener before the TextToSpeech constructor returns. Always post
      // the callback so mTts is published before any successful-init code can dereference it. UiThread.run()
      // is not sufficient because it executes synchronously when the callback already arrives on the main thread.
      mTts = new TextToSpeech(
          context, status -> postInitializationCallback(() -> handleInitializationResult(context, generation, status)));
    }
    catch (RuntimeException e)
    {
      // A vendor engine can fail while binding/constructing. Invalidate any callback it may already have posted
      // and fail closed for TTS without taking down the map process.
      ++mInitGeneration;
      Logger.e(TAG, "Failed to create TextToSpeech", e);
      mInitializing = false;
      lockDown();
      notifyStateChanged();
    }
  }

  // Package-private for the instrumentation regression test. This must remain an unconditional queue operation.
  static void postInitializationCallback(@NonNull Runnable callback)
  {
    UiThread.runLater(callback);
  }

  private void handleInitializationResult(@NonNull Context context, int generation, int status)
  {
    // Stale callback from a TextToSpeech we've already shut down via onChange().
    if (generation != mInitGeneration)
      return;

    final TextToSpeech tts = mTts;
    if (tts == null)
    {
      // Defensive fallback: the queued-callback contract above should make this unreachable, but a broken
      // implementation must never turn TTS availability into an application-startup crash.
      Logger.e(TAG, "TextToSpeech init callback has no current engine");
      ++mInitGeneration;
      mInitializing = false;
      lockDown();
      notifyStateChanged();
      return;
    }

    if (status != TextToSpeech.SUCCESS)
    {
      Logger.e(TAG, "Failed to initialize TextToSpeech, status=" + status);
      ++mInitGeneration;
      shutdownTts();
      mInitializing = false;
      lockDown();
      notifyStateChanged();
      return;
    }

    try
    {
      // A working saved voice needs one availability check, not a Binder
      // round trip per supported language. Settings still lists every voice.
      final boolean savedVoice = Config.isInCar() && useSavedVoice(tts);
      // A failed language call can synchronously notify the active route and start a new bind.
      // Only the callback for that bind may clear its initializing flag or publish readiness.
      if (generation != mInitGeneration || tts != mTts)
        return;
      if (savedVoice)
      {
        mHasUsableLanguage = true;
        updateTurnNotifications(Config.TTS.isEnabled());
      }
      else
      {
        refreshLanguages();
        if (generation != mInitGeneration || tts != mTts)
          return;
      }

      // refreshLanguages() can lock TTS down when the engine is unusable. A missing selected/downloaded language is
      // not itself an engine failure; keep the configured engine available so settings can recover it later.
      if (mUnavailable)
      {
        mInitializing = false;
        notifyStateChanged();
        return;
      }

      requireTtsSuccess("setSpeechRate", tts.setSpeechRate(SPEECH_RATE));
      requireTtsSuccess("setAudioAttributes", tts.setAudioAttributes(AudioFocusManager.AUDIO_ATTRIBUTES));
      requireTtsSuccess("setOnUtteranceProgressListener",
                        tts.setOnUtteranceProgressListener(mUtteranceProgressListener));
      mAudioFocusManager = new AudioFocusManager(context, this::stop);
      mParams.putFloat(TextToSpeech.Engine.KEY_PARAM_VOLUME, Config.TTS.getVolume());
    }
    catch (RuntimeException e)
    {
      if (generation != mInitGeneration || tts != mTts)
        return;
      // TTS is an external system/vendor service. A malformed or incompatible engine must fail closed for
      // navigation speech rather than crash Organic Maps during startup.
      Logger.e(TAG, "Failed to configure TextToSpeech", e);
      ++mInitGeneration;
      shutdownTts();
      mInitializing = false;
      lockDown();
      notifyStateChanged();
      return;
    }

    mInitializing = false;
    if (Config.isInCar())
      Logger.i(TAG, "Voice initialized " + getState());
    if (mReloadTriggered && sOnReloadCallback != null)
    {
      sOnReloadCallback.run();
      mReloadTriggered = false;
    }
    notifyStateChanged();
  }

  private boolean useSavedVoice(@NonNull TextToSpeech tts)
  {
    final String selected = Config.TTS.getLanguage();
    if (TextUtils.isEmpty(selected))
      return false;
    for (Pair<String, String> entry : getSupportedLanguages())
    {
      if (!selected.equals(LanguageData.internalCodeFor(entry.first)))
        continue;
      try
      {
        final LanguageData voice = new LanguageData(entry.first, entry.second, tts);
        return voice.downloaded && setLanguageInternal(voice);
      }
      catch (LanguageData.NotAvailableException unavailable)
      {
        return false;
      }
    }
    return false;
  }

  private static void requireTtsSuccess(@NonNull String operation, int status)
  {
    if (status != TextToSpeech.SUCCESS)
      throw new IllegalStateException(operation + " failed, status=" + status);
  }

  private void ensureEngineObserver(@NonNull Context context)
  {
    if (mTtsEngineObserver != null)
      return;

    final ContentObserver observer = new ContentObserver(new Handler(Looper.getMainLooper())) {
      @Override
      public void onChange(boolean selfChange)
      {
        Logger.d(TAG, "System TTS engine changed – reloading TTS engine");
        mReloadTriggered = true;
        // Invalidate a queued callback before replacing its engine.
        ++mInitGeneration;
        shutdownTts();
        mUnavailable = false;
        mInitializing = false;
        initialize(context);
      }
    };

    try
    {
      context.getContentResolver().registerContentObserver(Settings.Secure.getUriFor("tts_default_synth"), false,
                                                           observer);
      mTtsEngineObserver = observer;
    }
    catch (RuntimeException e)
    {
      // Observer support is recovery-only. A vendor ROM which rejects it must not make app/TTS startup fatal;
      // changing the system TTS engine will simply require a process restart on that device.
      Logger.w(TAG, "Failed to observe system TTS engine changes", e);
    }
  }

  private void failClosedForEngine(int generation, @NonNull String operation, @NonNull RuntimeException e,
                                   @Nullable Integer failedQueue)
  {
    Logger.e(TAG, "TextToSpeech failed while " + operation, e);
    // Vendor callbacks are not guaranteed to run on the main thread. Keep the native turn-notification update made
    // by lockDown()/setEnabled() on the normal UI-thread path, and never let an old engine failure disable a new one.
    UiThread.run(() -> {
      if (generation != mInitGeneration || !shutdownTts(failedQueue))
        return;
      ++mInitGeneration;
      mInitializing = false;
      lockDown();
      notifyStateChanged();
    });
  }

  private void shutdownTts()
  {
    shutdownTts(null);
  }

  // A failed submission may transfer one fresh error cue to the new epoch. Engine replacement,
  // language changes and ordinary shutdown must only invalidate the old queue.
  private boolean shutdownTts(@Nullable Integer failedQueue)
  {
    final TextToSpeech tts;
    synchronized (mPlaybackLock)
    {
      if (failedQueue != null && failedQueue != mUtteranceGeneration.get())
        return false;
      tts = mTts;
      mTts = null;
      // The current queue still owns audio focus at this point. Release it before invalidating the generation so
      // its now-stale completion callback is not the only path which could abandon that focus.
      releaseAudioFocusSafely();
      clearPlaybackCheckLocked();
      final int generation = mUtteranceGeneration.incrementAndGet();
      if (failedQueue != null && mSpeechFailure != null)
        postSpeechFailure(mSpeechFailure, generation, mSpeechStartMs);
      mSpeechFailure = null;
      mPendingUtterances.clear();
      mAudioFocusManager = null;
    }
    if (tts == null)
      return true;

    try
    {
      tts.shutdown();
    }
    catch (RuntimeException e)
    {
      Logger.w(TAG, "Failed to shutdown TextToSpeech", e);
    }
    return true;
  }

  private void releaseAudioFocusSafely()
  {
    final AudioFocusManager audioFocusManager = mAudioFocusManager;
    if (audioFocusManager == null)
      return;

    try
    {
      audioFocusManager.releaseAudioFocus();
    }
    catch (RuntimeException e)
    {
      Logger.w(TAG, "Failed to release TTS audio focus", e);
    }
  }

  private void releaseAudioFocusIfCurrent(int utteranceGeneration)
  {
    synchronized (mPlaybackLock)
    {
      if (utteranceGeneration != mUtteranceGeneration.get())
        return;
      releaseAudioFocusSafely();
    }
  }

  private static boolean isReady()
  {
    return INSTANCE.mTts != null && !INSTANCE.mUnavailable && !INSTANCE.mInitializing && INSTANCE.mHasUsableLanguage;
  }

  /**
   * Registers a listener invoked on the UI thread whenever the TTS lifecycle state may have
   * changed (init success / init failure / lockdown / enable toggle). Callers must remove
   * the listener (via {@link #removeStateChangedListener}) when their host Activity is
   * destroyed to avoid leaking its context.
   */
  public static void addStateChangedListener(@NonNull Runnable listener)
  {
    sStateChangedListeners.add(listener);
  }

  public static void removeStateChangedListener(@NonNull Runnable listener)
  {
    sStateChangedListeners.remove(listener);
  }

  private static void notifyStateChanged()
  {
    // CopyOnWriteArrayList iteration is safe under concurrent add/remove.
    for (Runnable listener : sStateChangedListeners)
      UiThread.run(listener);
  }

  @NonNull
  public static State getState()
  {
    if (INSTANCE.mUnavailable)
      return State.UNAVAILABLE;
    if (INSTANCE.mTts == null || INSTANCE.mInitializing)
      return State.INITIALIZING;
    if (!INSTANCE.mHasUsableLanguage)
      return State.NEEDS_LANGUAGE;
    return Config.TTS.isEnabled() ? State.READY_ON : State.READY_OFF;
  }

  public void speak(@NonNull String textToSpeak)
  {
    if (!isReady())
      return;

    if (!speakSequence(new String[] {textToSpeak}, null))
      stop();
  }

  public void playTurnNotifications(@NonNull String[] turnNotifications)
  {
    playTurnNotifications(turnNotifications, null);
  }

  /** Returns whether this direction took ownership of guidance, including its error handling. */
  public boolean playTurnNotifications(@NonNull String[] turnNotifications, @Nullable Runnable onSpeechFailure)
  {
    if (!isReady() || turnNotifications.length == 0)
      return false;

    if (speakSequence(turnNotifications, onSpeechFailure))
      return true;

    stop();
    return false;
  }

  public enum TestResult
  {
    DONE,
    FAILED,
    TIMEOUT,
    NO_FOCUS,
    BUSY
  }

  // Guarded by mPlaybackLock. Only the current queue may have a pending check.
  @Nullable
  private Consumer<TestResult> mVoiceTest;
  @Nullable
  private Runnable mPlaybackCheck;

  @MainThread
  public void testVoice(@NonNull String text, @NonNull Consumer<TestResult> report)
  {
    if (!Config.isInCar() || !isEnabled())
      return;
    if (!speakSequence(new String[] {text}, null, report))
    {
      cancelVoiceTest(report);
      report.accept(TestResult.FAILED);
    }
  }

  @MainThread
  public void cancelVoiceTest(@NonNull Consumer<TestResult> report)
  {
    synchronized (mPlaybackLock)
    {
      if (mVoiceTest == report)
        stop();
    }
  }

  // Guarded by mPlaybackLock. The final direction keeps its normal terminal
  // callbacks without retaining the departed service for a backup.
  private boolean mFinishingArrival;

  public void finishArrival()
  {
    synchronized (mPlaybackLock)
    {
      if (mVoiceTest != null)
        return;
      mSpeechFailure = null;
      if (mPendingUtterances.isEmpty() || mFinishingArrival)
        return;
      // The route has ended. Bound only this final prompt even when the
      // engine loses its completion callback and never reports idle.
      clearPlaybackCheckLocked();
      mFinishingArrival = true;
      final int generation = mUtteranceGeneration.get();
      mPlaybackCheck = () -> cancelArrival(generation);
      UiThread.runLater(mPlaybackCheck, 10000L);
    }
  }

  public void cancelArrival()
  {
    cancelArrival(mUtteranceGeneration.get());
  }

  private void cancelArrival(int generation)
  {
    synchronized (mPlaybackLock)
    {
      if (generation == mUtteranceGeneration.get() && mFinishingArrival)
        stop();
    }
  }

  private void clearPlaybackCheckLocked()
  {
    mFinishingArrival = false;
    if (mPlaybackCheck != null)
      UiThread.cancelDelayedTasks(mPlaybackCheck);
    mPlaybackCheck = null;
    mVoiceTest = null;
  }

  // A disconnected service may never send onDone/onStop. Check off the UI thread,
  // only if the queue is still pending. A long direction must never be stopped by a timer.
  private void watchRouteSpeechLocked(@NonNull TextToSpeech tts, int generation)
  {
    mPlaybackCheck = () -> ThreadPool.getWorker().execute(() -> checkRouteSpeech(tts, generation));
    UiThread.runLater(mPlaybackCheck, 10000L);
  }

  private void checkRouteSpeech(@NonNull TextToSpeech tts, int generation)
  {
    synchronized (mPlaybackLock)
    {
      if (generation != mUtteranceGeneration.get() || mPendingUtterances.isEmpty())
        return;
    }
    try
    {
      if (tts.isSpeaking())
      {
        synchronized (mPlaybackLock)
        {
          if (!mFinishingArrival && generation == mUtteranceGeneration.get() && !mPendingUtterances.isEmpty())
            watchRouteSpeechLocked(tts, generation);
        }
        return;
      }
    }
    catch (RuntimeException e)
    {
      // A disconnected engine may never deliver a terminal callback. Relinquish only
      // this generation's focus, without stopping speech or issuing a late cue.
      Logger.w(TAG, "Cannot check navigation speech activity", e);
    }
    UiThread.runLater(() -> releaseIdleSpeech(generation));
  }

  private void releaseIdleSpeech(int generation)
  {
    synchronized (mPlaybackLock)
    {
      if (generation != mUtteranceGeneration.get() || mPendingUtterances.isEmpty())
        return;
      Logger.w(TAG, "Navigation speech idle without completion " + generation);
      clearPlaybackCheckLocked();
      mPendingUtterances.clear();
      mSpeechFailure = null;
      mUtteranceGeneration.incrementAndGet();
      releaseAudioFocusSafely();
    }
  }

  private void beginVoiceTestLocked(@NonNull Consumer<TestResult> report, int generation)
  {
    Logger.i(TAG, "Voice test submitted " + generation);
    mVoiceTest = report;
    // Some engines accept speak() without ever sending a terminal callback. Bound focus ownership
    // only for this short, fixed preview. Never impose a duration limit on real directions.
    mPlaybackCheck = () ->
    {
      synchronized (mPlaybackLock)
      {
        if (mVoiceTest != report || generation != mUtteranceGeneration.get())
          return;
        stop();
      }
      Logger.w(TAG, "Voice test timeout " + generation);
      report.accept(TestResult.TIMEOUT);
    };
    UiThread.runLater(mPlaybackCheck, 10000L);
  }

  private void finishVoiceTestLocked(@NonNull Completion completion)
  {
    final Consumer<TestResult> report = mVoiceTest;
    clearPlaybackCheckLocked();
    if (report == null)
      return;
    postTestResultLocked(report, completion == Completion.DONE ? TestResult.DONE : TestResult.FAILED);
  }

  private void postTestResultLocked(@NonNull Consumer<TestResult> report, @NonNull TestResult result)
  {
    final int generation = mUtteranceGeneration.get();
    UiThread.runLater(() -> {
      if (generation == mUtteranceGeneration.get())
        report.accept(result);
    });
  }

  private void postSpeechFailure(@NonNull Runnable failure, int generation, long startMs)
  {
    // No stored directions and no retries. Never notify after replacement, stop or a late engine timeout.
    UiThread.runLater(() -> {
      synchronized (mPlaybackLock)
      {
        if (generation != mUtteranceGeneration.get())
          return;
        mSpeechFailure = null;
      }
      // A queue exception shuts down the engine, but must still respect the saved voice intent.
      if (Config.TTS.isEnabled() && SystemClock.elapsedRealtime() - startMs <= 2000L)
        failure.run();
    });
  }

  private boolean speakSequence(@NonNull String[] texts, @Nullable Runnable onSpeechFailure)
  {
    return speakSequence(texts, onSpeechFailure, null);
  }

  private boolean speakSequence(@NonNull String[] texts, @Nullable Runnable onSpeechFailure,
                                @Nullable Consumer<TestResult> test)
  {
    if (!Config.TTS.isEnabled() || texts.length == 0)
      return false;

    final TextToSpeech tts = mTts;
    final AudioFocusManager audioFocusManager = mAudioFocusManager;
    if (tts == null || audioFocusManager == null)
      return false;

    final int utteranceGeneration;
    try
    {
      synchronized (mPlaybackLock)
      {
        // Never let a second tap flush an active direction or restart a preview.
        if (test != null && !mPendingUtterances.isEmpty())
        {
          postTestResultLocked(test, TestResult.BUSY);
          return true;
        }
        // Start the new playback epoch before requesting focus. A late callback which already acquired this lock
        // therefore finishes/relinquishes the old focus first; any later old callback observes the new generation and
        // cannot touch the replacement queue or focus.
        clearPlaybackCheckLocked();
        mSpeechFailure = null;
        utteranceGeneration = mUtteranceGeneration.incrementAndGet();
        mPendingUtterances.clear();
        if (!audioFocusManager.requestAudioFocus())
        {
          if (test == null)
            return false;
          postTestResultLocked(test, TestResult.NO_FOCUS);
          return true;
        }
      }
    }
    catch (RuntimeException e)
    {
      Logger.w(TAG, "Failed to request TTS audio focus", e);
      return false;
    }

    // Allow the music ramp to settle before the first syllable, once per direction.
    final boolean addMusicDelay = audioFocusManager.isMusicActive();
    final String silentId = addMusicDelay ? makeUtteranceId(utteranceGeneration, TTS_SILENT_UTTERANCE_ID) : null;
    final String[] ids = new String[texts.length];
    synchronized (mPlaybackLock)
    {
      if (utteranceGeneration != mUtteranceGeneration.get())
        return false;

      // Reserve every callback in this sequence before crossing into vendor code. A broken TTS implementation may
      // invoke onDone/onError before speak()/playSilentUtterance() returns; pre-accounting prevents such a callback
      // from observing zero, releasing focus, and then having the caller resurrect the queue count afterwards.
      // Some engines omit the silence callback. Only speech owns InCar completion.
      if (silentId != null && !Config.isInCar())
        mPendingUtterances.add(silentId);
      for (int i = 0; i < ids.length; ++i)
      {
        ids[i] = makeUtteranceId(utteranceGeneration, Integer.toString(i));
        mPendingUtterances.add(ids[i]);
      }
      if (test != null)
        beginVoiceTestLocked(test, utteranceGeneration);
      else if (Config.isInCar())
        watchRouteSpeechLocked(tts, utteranceGeneration);
      if (onSpeechFailure != null && Config.isInCar())
      {
        mSpeechStartMs = SystemClock.elapsedRealtime();
        mSpeechFailure = onSpeechFailure;
      }
    }

    final int generation = mInitGeneration;
    try
    {
      boolean delayed = false;
      if (silentId != null)
      {
        try
        {
          delayed = tts.playSilentUtterance(Config.isInCar() ? 150L : TTS_SPEAK_DELAY_MILLIS, TextToSpeech.QUEUE_FLUSH,
                                            silentId)
                 == TextToSpeech.SUCCESS;
        }
        catch (RuntimeException e)
        {
          if (!Config.isInCar())
            throw e;
          Logger.w(TAG, "Submitting direction without lead time", e);
        }
        if (!delayed && !Config.isInCar())
          return false;
      }

      if (Config.isInCar())
        Logger.i(TAG, "Voice submitting " + utteranceGeneration);
      for (int i = 0; i < texts.length; ++i)
      {
        // A callback into the app during speak() can stop or replace this queue.
        // Never append the old "then" to a new turn, or stop its new owner.
        if (utteranceGeneration != mUtteranceGeneration.get())
          return true;
        final int queueMode = i == 0 && !delayed ? TextToSpeech.QUEUE_FLUSH : TextToSpeech.QUEUE_ADD;
        int result;
        try
        {
          result = tts.speak(texts[i], queueMode, mParams, ids[i]);
        }
        catch (RuntimeException e)
        {
          if (i == 0 || !Config.isInCar())
            throw e;
          // Keep an already admitted direction alive, as for a returned rejection below.
          Logger.w(TAG, "Navigation follow-up failed " + ids[i], e);
          result = TextToSpeech.ERROR;
        }
        if (result != TextToSpeech.SUCCESS)
        {
          if (utteranceGeneration != mUtteranceGeneration.get())
            return true;
          Logger.w(TAG, "Voice submission rejected " + ids[i]);
          if (test != null)
          {
            // A synchronous onError may already have retired this preview.
            handleStop(ids[i], Completion.ERROR);
            return true;
          }
          if (i > 0 && Config.isInCar())
          {
            // A rejected "then" must not stop the turn already accepted by the engine.
            // Retire only the rejected and unsubmitted suffix. A concurrent callback
            // may already have accounted for this ID. Earlier parts still own focus.
            for (int j = i; j < ids.length; ++j)
              handleStop(ids[j], Completion.ERROR);
            return true;
          }
          if (i == 0 && onSpeechFailure != null && Config.isInCar())
          {
            synchronized (mPlaybackLock)
            {
              // A synchronous callback may have settled this queue already.
              // Completion or interruption of even one part disarms the cue.
              if (utteranceGeneration != mUtteranceGeneration.get() || mPendingUtterances.isEmpty())
                return true;
              final Runnable failure = mSpeechFailure;
              final long startMs = mSpeechStartMs;
              stop();
              if (failure != null)
                postSpeechFailure(failure, mUtteranceGeneration.get(), startMs);
            }
            return true;
          }
          return false;
        }
      }
      return true;
    }
    catch (RuntimeException e)
    {
      failClosedForEngine(generation, "queueing speech", e, utteranceGeneration);
      // Shutdown owns cleanup. A second stop would invalidate the queued backup cue.
      return test == null;
    }
  }

  public void stop()
  {
    // An engine can lose its selected language during playback. Release that queue even when no longer ready.
    synchronized (mPlaybackLock)
    {
      if (!isReady() && mPendingUtterances.isEmpty())
      {
        // The service can end between an engine failure and its posted backup cue.
        mUtteranceGeneration.incrementAndGet();
        return;
      }
      clearPlaybackCheckLocked();
      mSpeechFailure = null;
      mUtteranceGeneration.incrementAndGet();
      releaseAudioFocusSafely();
      mPendingUtterances.clear();
      final TextToSpeech tts = mTts;
      if (tts != null)
      {
        try
        {
          // Keep stop under the same playback boundary so an old stop request cannot race a replacement queue and
          // stop the newly-started speech after that queue has acquired focus.
          tts.stop();
        }
        catch (RuntimeException e)
        {
          Logger.w(TAG, "Failed to stop TextToSpeech", e);
        }
      }
    }
  }

  public static boolean isEnabled()
  {
    return getState() == State.READY_ON;
  }

  public static void setEnabled(boolean enabled)
  {
    final boolean wasEnabled = Config.TTS.isEnabled();
    Config.TTS.setEnabled(enabled);
    updateTurnNotifications(enabled);
    if (wasEnabled != enabled)
    {
      if (Config.isInCar())
      {
        if (!enabled)
        {
          INSTANCE.cancelNavigationPreparation();
          INSTANCE.stop();
        }
        Logger.i(TAG, "Voice enabled " + enabled);
      }
      notifyStateChanged();
    }
  }

  private static void updateTurnNotifications(boolean enabled)
  {
    final Context context = INSTANCE.mContext;
    final boolean fallbackEnabled = context != null && OfflineNavigationVoicePack.isFallbackEnabled(context);
    nativeEnableTurnNotifications(
        TtsFallbackPolicy.shouldGenerateNotifications(enabled, Config.isInCar(), fallbackEnabled));
  }

  public float getVolume()
  {
    return Config.TTS.getVolume();
  }

  public void setVolume(final float volume)
  {
    mParams.putFloat(TextToSpeech.Engine.KEY_PARAM_VOLUME, volume);
    Config.TTS.setVolume(volume);
  }

  private boolean getUsableLanguages(List<LanguageData> outList)
  {
    for (final Pair<String, String> langNamePair : getSupportedLanguages())
    {
      try
      {
        outList.add(new LanguageData(langNamePair.first, langNamePair.second, mTts));
      }
      catch (LanguageData.NotAvailableException ex)
      {
        Logger.w(TAG, "Failed to get usable languages " + ex.getMessage());
      }
      catch (RuntimeException e)
      {
        Logger.e(TAG, "Failed to get usable languages", e);
        lockDown();
        return false;
      }
    }

    return true;
  }

  private @Nullable LanguageData refreshLanguagesInternal(List<LanguageData> outList)
  {
    if (!getUsableLanguages(outList))
      return null;

    if (outList.isEmpty())
    {
      // No supported languages found, lock down TTS :(
      lockDown();
      return null;
    }

    LanguageData res = getSelectedLanguage(outList);
    if (res == null || !res.downloaded)
      // Selected locale is not available or not downloaded
      res = getDefaultLanguage(outList);

    if (res == null || !res.downloaded)
    {
      // A missing voice may be temporary while the engine loads its data.
      if (!Config.isInCar())
        Config.TTS.setEnabled(false);
      return null;
    }

    return res;
  }

  public @NonNull List<LanguageData> refreshLanguages()
  {
    List<LanguageData> res = new ArrayList<>();
    if (mUnavailable || mTts == null)
      return res;

    final int generation = mInitGeneration;
    final LanguageData lang = refreshLanguagesInternal(res);
    final boolean usable = lang != null && setLanguage(lang);
    if (generation != mInitGeneration)
    {
      res.clear();
      return res;
    }
    mHasUsableLanguage = usable;

    updateTurnNotifications(Config.TTS.isEnabled() && (!Config.isInCar() || mHasUsableLanguage));
    // During initialization the callback publishes the final state after configuring audio.
    if (!mInitializing)
      notifyStateChanged();
    return res;
  }

  @NonNull
  private List<Pair<String, String>> getSupportedLanguages()
  {
    if (sSupportedLanguages == null)
      sSupportedLanguages = nativeGetSupportedLanguages();
    return sSupportedLanguages;
  }

  private native static void nativeEnableTurnNotifications(boolean enable);
  private native static boolean nativeAreTurnNotificationsEnabled();
  private native static void nativeSetTurnNotificationsLocale(String code);
  private native static String nativeGetTurnNotificationsLocale();
  @NonNull
  private native static List<Pair<String, String>> nativeGetSupportedLanguages();
}

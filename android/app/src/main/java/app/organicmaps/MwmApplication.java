package app.organicmaps;

import static app.organicmaps.sdk.location.LocationState.LOCATION_TAG;

import android.app.Activity;
import android.app.Application;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.Build;
import android.os.Bundle;
import android.os.SystemClock;
import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.annotation.UiThread;
import androidx.lifecycle.DefaultLifecycleObserver;
import androidx.lifecycle.Lifecycle;
import androidx.lifecycle.LifecycleObserver;
import androidx.lifecycle.LifecycleOwner;
import androidx.lifecycle.ProcessLifecycleOwner;
import androidx.preference.PreferenceManager;
import app.organicmaps.background.OsmUploadScheduler;
import app.organicmaps.downloader.DownloaderNotifier;
import app.organicmaps.incar.InCarBudgetRendering;
import app.organicmaps.incar.InCarDrivingUi;
import app.organicmaps.incar.InCarDrivingViewController;
import app.organicmaps.incar.InCarQuickDestinationsUi;
import app.organicmaps.incar.InCarRouteResumeController;
import app.organicmaps.incar.InCarSettingsStore;
import app.organicmaps.location.TrackRecordingService;
import app.organicmaps.routing.NavigationService;
import app.organicmaps.sdk.Map;
import app.organicmaps.sdk.OrganicMaps;
import app.organicmaps.sdk.display.DisplayManager;
import app.organicmaps.sdk.location.LocationHelper;
import app.organicmaps.sdk.location.LocationState;
import app.organicmaps.sdk.location.LocationUtils;
import app.organicmaps.sdk.location.SensorHelper;
import app.organicmaps.sdk.location.TrackRecorder;
import app.organicmaps.sdk.maplayer.isolines.IsolinesManager;
import app.organicmaps.sdk.maplayer.subway.SubwayManager;
import app.organicmaps.sdk.routing.RoutingController;
import app.organicmaps.sdk.util.Config;
import app.organicmaps.sdk.util.log.Logger;
import app.organicmaps.util.InCarVisuals;
import app.organicmaps.util.ThemeSwitcher;
import app.organicmaps.util.Utils;
import java.io.IOException;
import java.lang.ref.WeakReference;

public class MwmApplication extends Application implements Application.ActivityLifecycleCallbacks
{
  @NonNull
  private static final String TAG = MwmApplication.class.getSimpleName();

  @SuppressWarnings("NotNullFieldNotInitialized")
  @NonNull
  private OrganicMaps mOrganicMaps;

  @NonNull
  private final MapRegistration mMapRegistration = new MapRegistration();

  @SuppressWarnings("NotNullFieldNotInitialized")
  @NonNull
  private DisplayManager mDisplayManager;

  @Nullable
  private InCarDrivingViewController mInCarDrivingViewController;

  @Nullable
  private InCarRouteResumeController mInCarRouteResumeController;

  @Nullable
  private WeakReference<Activity> mTopActivity;
  // Deferred Android recovery delivery only; position and the pending camera request remain native-owned.
  private long mPendingInCarRecenterRecoveryDeadlineMs;

  @SuppressWarnings("NotNullFieldNotInitialized")
  @NonNull
  public static MwmApplication sInstance;

  @UiThread
  @Nullable
  public Activity getTopActivity()
  {
    return mTopActivity != null ? mTopActivity.get() : null;
  }

  @UiThread
  void requestInCarRecenterRecovery(long deadlineMs)
  {
    if (!BuildConfig.IS_IN_CAR || deadlineMs <= SystemClock.elapsedRealtime()
        || deadlineMs <= mPendingInCarRecenterRecoveryDeadlineMs)
      return;
    mPendingInCarRecenterRecoveryDeadlineMs = deadlineMs;
    retryPendingInCarRecenterRecovery();
  }

  @UiThread
  private void retryPendingInCarRecenterRecovery()
  {
    final long deadlineMs = mPendingInCarRecenterRecoveryDeadlineMs;
    if (deadlineMs <= SystemClock.elapsedRealtime()
        || (getTopActivity() instanceof MwmActivity current && current.recoverInCarRecenterLocation(deadlineMs)))
      mPendingInCarRecenterRecoveryDeadlineMs = 0;
  }

  @Nullable
  public SubwayManager getSubwayManager()
  {
    return getOrganicMaps().getSubwayManager();
  }

  @NonNull
  public IsolinesManager getIsolinesManager()
  {
    return getOrganicMaps().getIsolinesManager();
  }

  @NonNull
  public LocationHelper getLocationHelper()
  {
    return getOrganicMaps().getLocationHelper();
  }

  @NonNull
  public SensorHelper getSensorHelper()
  {
    return getOrganicMaps().getSensorHelper();
  }

  @NonNull
  public DisplayManager getDisplayManager()
  {
    return mDisplayManager;
  }

  @Nullable
  public InCarDrivingViewController getInCarDrivingViewController()
  {
    return mInCarDrivingViewController;
  }

  @NonNull
  public OrganicMaps getOrganicMaps()
  {
    return mOrganicMaps;
  }

  @NonNull
  public static MwmApplication from(@NonNull Context context)
  {
    return (MwmApplication) context.getApplicationContext();
  }

  @NonNull
  public static SharedPreferences prefs(@NonNull Context context)
  {
    return from(context).getOrganicMaps().getPreferences();
  }

  @Override
  public void onCreate()
  {
    super.onCreate();
    Logger.i(TAG, "Initializing application");

    sInstance = this;

    PreferenceManager.setDefaultValues(this, R.xml.prefs_main, false);
    mOrganicMaps = new OrganicMaps(getApplicationContext(), BuildConfig.FLAVOR, BuildConfig.APPLICATION_ID,
                                   BuildConfig.VERSION_CODE, BuildConfig.VERSION_NAME, BuildConfig.IS_IN_CAR);
    if (BuildConfig.IS_IN_CAR)
    {
      try
      {
        mInCarDrivingViewController = new InCarDrivingViewController(this, getLocationHelper());
      }
      catch (RuntimeException e)
      {
        Logger.e(TAG, "InCar Driving View controller initialization failed; continuing without it.", e);
      }
    }

    if (BuildConfig.IS_IN_CAR)
      mInCarRouteResumeController = new InCarRouteResumeController(this);

    DownloaderNotifier.createNotificationChannel(this);
    initNavigationService();
    // A route can outlive or briefly have no UI host. Only route transitions
    // stop voice guidance, including notification Stop, planning and arrival.
    RoutingController.get().addNavigationStateListener(navigating -> {
      if (navigating)
        ensureNavigationService();
      else
      {
        NavigationService.stopService(this);
        onNavigationOrRecordingStopped();
      }
    });
    TrackRecordingService.createNotificationChannel(this);

    registerActivityLifecycleCallbacks(this);
    mDisplayManager = new DisplayManager();
  }

  public boolean initOrganicMaps(@Nullable Runnable onComplete) throws IOException
  {
    if (mMapRegistration.isReady())
      return false;
    ThemeSwitcher.INSTANCE.initialize(this);
    // Native initialization starts detached map registration. Framework allocation
    // alone cannot release a recreated Splash or a caller following Android Auto.
    mOrganicMaps.init(() -> {
      if (BuildConfig.IS_IN_CAR)
      {
        app.organicmaps.incar.InCarCompactStartupState.INSTANCE.coreReady();
        app.organicmaps.incar.InCarCompactStartupProvider.changed(this);
      }
      ThemeSwitcher.INSTANCE.synchronizeApplicationTheme();
      ProcessLifecycleOwner.get().getLifecycle().addObserver(mProcessLifecycleObserver);
      if (BuildConfig.IS_IN_CAR)
      {
        runInCarDrivingViewController("framework attachment", InCarDrivingViewController::onFrameworkReady);
        InCarBudgetRendering.applyCurrent(this);
      }
      mMapRegistration.complete();
    });
    return mMapRegistration.await(onComplete);
  }

  public boolean areMapsReady()
  {
    return mMapRegistration.isReady();
  }

  void cancelMapHandoff(@NonNull Runnable onComplete)
  {
    mMapRegistration.remove(onComplete);
  }

  private final LifecycleObserver mProcessLifecycleObserver = new DefaultLifecycleObserver() {
    @Override
    public void onStart(@NonNull LifecycleOwner owner)
    {
      MwmApplication.this.onForeground();
    }

    @Override
    public void onStop(@NonNull LifecycleOwner owner)
    {
      MwmApplication.this.onBackground();
    }
  };

  @Override
  public void onActivityCreated(@NonNull Activity activity, @Nullable Bundle savedInstanceState)
  {}

  @Override
  public void onActivityStarted(@NonNull Activity activity)
  {
    if (BuildConfig.IS_IN_CAR && activity instanceof MwmActivity)
      runInCarDrivingViewController("map activity attachment", InCarDrivingViewController::onMapActivityStarted);
  }

  @Override
  public void onActivityResumed(@NonNull Activity activity)
  {
    Logger.d(TAG, "activity = " + activity);
    if (mOrganicMaps.arePlatformAndCoreInitialized())
      ThemeSwitcher.INSTANCE.synchronizeApplicationTheme();
    Utils.showOnLockScreen(Config.isShowOnLockScreenEnabled(), activity);
    getSensorHelper().setRotation(activity.getWindowManager().getDefaultDisplay().getRotation());

    // The resumed Activity is authoritative before any InCar callback reads getTopActivity().
    mTopActivity = new WeakReference<>(activity);
    if (BuildConfig.IS_IN_CAR && activity instanceof MwmActivity mapActivity)
    {
      mInCarRouteResumeController.onForeground();
      // A genuine return can follow a permission grant or rejected service start.
      ensureNavigationService();
      InCarVisuals.applyAndObserve(mapActivity);
      InCarQuickDestinationsUi.attach(mapActivity);
      runInCarDrivingViewController("map activity resume", controller -> {
        controller.onMapActivityResumed();
        InCarDrivingUi.attach(mapActivity, controller);
        if (Map.isEngineCreated())
          InCarBudgetRendering.applyCurrent(mapActivity);
      });
      retryPendingInCarRecenterRecovery();
    }
  }

  @Override
  public void onActivityPaused(@NonNull Activity activity)
  {
    Logger.d(TAG, "activity = " + activity);
    if (BuildConfig.IS_IN_CAR && activity instanceof MwmActivity)
      mInCarRouteResumeController.onBackground();
    mTopActivity = null;
  }

  @Override
  public void onActivityStopped(@NonNull Activity activity)
  {
    if (BuildConfig.IS_IN_CAR && activity instanceof MwmActivity)
      runInCarDrivingViewController("map activity detachment", InCarDrivingViewController::onMapActivityStopped);
  }

  void onInCarRenderingCreated()
  {
    runInCarDrivingViewController("rendering attachment", InCarDrivingViewController::onRenderingCreated);
    retryPendingInCarRecenterRecovery();
  }

  void onInCarRenderingDetached()
  {
    runInCarDrivingViewController("rendering detachment", InCarDrivingViewController::onRenderingDetached);
  }

  private void runInCarDrivingViewController(@NonNull String phase, @NonNull InCarControllerAction action)
  {
    final InCarDrivingViewController controller = mInCarDrivingViewController;
    if (controller == null)
      return;

    try
    {
      action.run(controller);
    }
    catch (RuntimeException exception)
    {
      disableInCarDrivingViewController(phase, controller, exception);
    }
  }

  private void disableInCarDrivingViewController(@NonNull String phase, @NonNull InCarDrivingViewController controller,
                                                 @NonNull RuntimeException exception)
  {
    mInCarDrivingViewController = null;
    try
    {
      controller.onFrameworkDetached();
    }
    catch (RuntimeException detachException)
    {
      exception.addSuppressed(detachException);
    }
    Logger.e(TAG, "InCar Driving View " + phase + " failed; continuing without it.", exception);
  }

  @FunctionalInterface
  private interface InCarControllerAction {
    void run(@NonNull InCarDrivingViewController controller);
  }

  @Override
  public void onActivitySaveInstanceState(@NonNull Activity activity, @NonNull Bundle outState)
  {
    Logger.d(TAG, "activity = " + activity + " outState = " + outState);
  }

  @Override
  public void onActivityDestroyed(@NonNull Activity activity)
  {
    Logger.d(TAG, "activity = " + activity);
    if (BuildConfig.IS_IN_CAR && activity instanceof MwmActivity mapActivity)
      InCarDrivingUi.release(mapActivity);
  }

  public void discardExpiredInCarRoute()
  {
    if (mInCarRouteResumeController != null)
      mInCarRouteResumeController.discardExpiredRoute();
  }

  private void onForeground()
  {
    Logger.d(TAG);

    if (BuildConfig.IS_IN_CAR && (!Map.isEngineCreated() || !LocationUtils.areLocationServicesTurnedOn(this)))
      return;
    getLocationHelper().resumeLocationInForeground(
        BuildConfig.IS_IN_CAR && !InCarSettingsStore.isExplicitLocationOff(this)
        && (mInCarDrivingViewController != null && mInCarDrivingViewController.isEnabled()
            || Config.isAutoStartLocationFollowAndRotateEnabled()));
  }

  private void onBackground()
  {
    Logger.d(TAG);

    if (!BuildConfig.IS_IN_CAR)
      OsmUploadScheduler.schedule(this);

    stopLocationInBackgroundIfUnused();
  }

  /** Reassess the location lease after either background feature ends. */
  public void onNavigationOrRecordingStopped()
  {
    if (!getOrganicMaps().arePlatformAndCoreInitialized())
      return;

    if (RoutingController.get().isNavigating() || TrackRecorder.nativeIsTrackRecordingEnabled())
      return;

    final boolean foreground =
        ProcessLifecycleOwner.get().getLifecycle().getCurrentState().isAtLeast(Lifecycle.State.STARTED);
    final boolean hasResumedActivity = getTopActivity() != null;
    final boolean active = getLocationHelper().isAcquisitionRequested();
    final boolean explicitlyOff = BuildConfig.IS_IN_CAR && InCarSettingsStore.isExplicitLocationOff(this);
    if (LocationFeatureStopPolicy.shouldStopExplicitlyOffProvider(foreground, active, explicitlyOff))
      getLocationHelper().stop();
    else if (LocationFeatureStopPolicy.shouldReassessBackground(foreground))
      stopLocationInBackgroundIfUnused();
    else if (LocationFeatureStopPolicy.shouldAdjustForegroundRate(
                 foreground, hasResumedActivity, active, LocationUtils.checkLocationPermission(this),
                 LocationUtils.areLocationServicesTurnedOn(this), explicitlyOff))
      getLocationHelper().restartWithNewMode();
  }

  private void stopLocationInBackgroundIfUnused()
  {
    if (!BuildConfig.IS_IN_CAR && !mDisplayManager.isDeviceDisplayUsed())
      Logger.i(LOCATION_TAG, "Android Auto is active, keeping location in the background");
    else if (RoutingController.get().isNavigating())
      Logger.i(LOCATION_TAG, "Navigation is in progress, keeping location in the background");
    else if (!BuildConfig.IS_IN_CAR
             && (!Map.isEngineCreated() || LocationState.getMode() == LocationState.PENDING_POSITION))
      Logger.i(LOCATION_TAG, "PENDING_POSITION mode, keeping location in the background");
    else if (TrackRecorder.nativeIsTrackRecordingEnabled())
      Logger.i(LOCATION_TAG, "Track Recordr is active, keeping location in the background");
    else if (mInCarDrivingViewController != null && mInCarDrivingViewController.shouldKeepLocationInBackground())
      Logger.i(LOCATION_TAG, "Visible InCar Driving View session is keeping location in the background");
    else
    {
      Logger.i(LOCATION_TAG, "Stopping location in the background");
      getLocationHelper().stop();
    }
  }

  private void ensureNavigationService()
  {
    if (RoutingController.get().isNavigating() && LocationUtils.checkFineLocationPermission(this))
      NavigationService.startForegroundService(this);
  }

  private void initNavigationService()
  {
    NavigationService.createNotificationChannel(this);
    NavigationService.setOrganicMaps(getOrganicMaps());
    NavigationService.setTtsFallbackSoundResource(BuildConfig.IS_IN_CAR ? R.raw.in_car_tts_fallback : 0);

    final int FLAG_IMMUTABLE = Build.VERSION.SDK_INT < Build.VERSION_CODES.M ? 0 : PendingIntent.FLAG_IMMUTABLE;
    final Intent contentIntent = new Intent(this, MwmActivity.class);
    final PendingIntent pendingIntent =
        PendingIntent.getActivity(this, 0, contentIntent, PendingIntent.FLAG_UPDATE_CURRENT | FLAG_IMMUTABLE);
    NavigationService.setOpenAppPendingIntent(pendingIntent);
  }
}

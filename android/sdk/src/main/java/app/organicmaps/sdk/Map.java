package app.organicmaps.sdk;

import android.content.Context;
import android.graphics.Rect;
import android.view.MotionEvent;
import android.view.Surface;
import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.annotation.VisibleForTesting;
import app.organicmaps.sdk.display.DisplayType;
import app.organicmaps.sdk.location.LocationHelper;
import app.organicmaps.sdk.util.Assert;
import app.organicmaps.sdk.util.Config;
import app.organicmaps.sdk.util.ROMUtils;
import app.organicmaps.sdk.util.Utils;
import app.organicmaps.sdk.util.concurrency.UiThread;
import app.organicmaps.sdk.util.log.Logger;

public final class Map
{
  public interface CallbackUnsupported
  {
    void report();
  }

  private static final String TAG = Map.class.getSimpleName();

  // Should correspond to android::MultiTouchAction from Framework.cpp
  public static final int NATIVE_ACTION_UP = 0x01;
  public static final int NATIVE_ACTION_DOWN = 0x02;
  public static final int NATIVE_ACTION_MOVE = 0x03;
  public static final int NATIVE_ACTION_CANCEL = 0x04;

  // Should correspond to gui::EWidget from skin.hpp
  public static final int WIDGET_RULER = 0x01;
  public static final int WIDGET_COMPASS = 0x02;
  public static final int WIDGET_COPYRIGHT = 0x04;
  public static final int WIDGET_SCALE_FPS_LABEL = 0x08;

  // Should correspond to dp::Anchor from drape_global.hpp
  public static final int ANCHOR_CENTER = 0x00;
  public static final int ANCHOR_LEFT = 0x01;
  public static final int ANCHOR_RIGHT = (ANCHOR_LEFT << 1);
  public static final int ANCHOR_TOP = (ANCHOR_RIGHT << 1);
  public static final int ANCHOR_BOTTOM = (ANCHOR_TOP << 1);
  public static final int ANCHOR_LEFT_TOP = (ANCHOR_LEFT | ANCHOR_TOP);
  public static final int ANCHOR_RIGHT_TOP = (ANCHOR_RIGHT | ANCHOR_TOP);
  public static final int ANCHOR_LEFT_BOTTOM = (ANCHOR_LEFT | ANCHOR_BOTTOM);
  public static final int ANCHOR_RIGHT_BOTTOM = (ANCHOR_RIGHT | ANCHOR_BOTTOM);

  // Should correspond to df::TouchEvent::INVALID_MASKED_POINTER from user_event_stream.cpp
  public static final int INVALID_POINTER_MASK = 0xFF;
  public static final int INVALID_TOUCH_ID = -1;

  @NonNull
  private final DisplayType mDisplayType;

  @Nullable
  private LocationHelper mLocationHelper;

  private boolean mExternalCompass;
  private int mCurrentCompassOffsetX;
  private int mCurrentCompassOffsetY;
  private int mBottomWidgetOffsetX;
  private int mBottomWidgetOffsetY;

  private int mHeight;
  private int mWidth;
  private int mLastAppliedSurfaceWidth;
  private int mLastAppliedSurfaceHeight;
  private boolean mRequireResize;
  private boolean mSurfaceCreated;
  // The native engine has one surface and one pair of listeners. A replacement
  // Activity can start before its predecessor receives surfaceDestroyed/onStop.
  // UI thread only. Tokens hold no reference to a View or Activity.
  private static Object sSurfaceOwner;
  private static Object sListenerOwner;
  private final Object mHost = new Object();
  private boolean mSurfaceAvailable;
  private long mPresentationOwner;
  private boolean mLaunchByDeepLink;
  @Nullable
  private MapRenderingListener mMapRenderingListener;
  @Nullable
  private CallbackUnsupported mCallbackUnsupported;

  private static int sCurrentDpi = 0;

  public Map(@NonNull DisplayType mapType)
  {
    mDisplayType = mapType;
    onCreate(false);
  }

  /** Compatibility constructor for retained SDK/car callers; Map no longer owns a Context. */
  public Map(@NonNull DisplayType mapType, @NonNull Context context)
  {
    this(mapType);
  }

  public void setLocationHelper(@NonNull LocationHelper locationHelper)
  {
    mLocationHelper = locationHelper;
  }

  void useExternalCompass()
  {
    mExternalCompass = true;
  }

  /**
   * Moves the map compass using the given offsets.
   *
   * @param context     Context.
   * @param offsetX     Pixel offset from the top. -1 to keep the previous value.
   * @param offsetY     Pixel offset from the right.  -1 to keep the previous value.
   * @param forceRedraw True to force the compass to redraw
   */
  public void updateCompassOffset(final Context context, int offsetX, int offsetY, boolean forceRedraw)
  {
    final int x = offsetX < 0 ? mCurrentCompassOffsetX : offsetX;
    final int y = offsetY < 0 ? mCurrentCompassOffsetY : offsetY;
    mCurrentCompassOffsetX = x;
    mCurrentCompassOffsetY = y;
    if (sSurfaceOwner != null && sSurfaceOwner != mHost)
      return;
    final int navPadding = Utils.dimen(context, R.dimen.nav_frame_padding);
    final int marginX = Utils.dimen(context, R.dimen.margin_compass) + navPadding;
    final int marginY = Utils.dimen(context, R.dimen.margin_compass_top) + navPadding;
    // Keep the renderer widget registered but outside both the drawing and hit-test area.
    final int centerX = mExternalCompass ? -Math.max(mWidth, mHeight) : mWidth - x - marginX;
    nativeSetupWidget(WIDGET_COMPASS, centerX, y + marginY, ANCHOR_CENTER);
    if (forceRedraw && sSurfaceOwner == mHost)
      nativeApplyWidgets();
  }

  public static void onCompassUpdated(double north, boolean forceRedraw)
  {
    nativeCompassUpdated(north, forceRedraw);
  }

  /**
   * Moves the ruler and copyright using the given offsets.
   *
   * @param context Context.
   * @param offsetX Pixel offset from the left.  -1 to keep the previous value.
   * @param offsetY Pixel offset from the bottom. -1 to keep the previous value.
   */
  public void updateBottomWidgetsOffset(final Context context, int offsetX, int offsetY)
  {
    final int x = offsetX < 0 ? mBottomWidgetOffsetX : offsetX;
    final int y = offsetY < 0 ? mBottomWidgetOffsetY : offsetY;
    mBottomWidgetOffsetX = x;
    mBottomWidgetOffsetY = y;
    if (sSurfaceOwner != mHost)
      return;
    setupBottomWidgets(context);
    nativeApplyWidgets();
  }

  /**
   * Moves my position arrow to the given offset.
   *
   * @param offsetY Pixel offset from the bottom.
   */
  public void updateMyPositionRoutingOffset(int offsetY)
  {
    if (sSurfaceOwner == null || sSurfaceOwner == mHost)
      nativeUpdateMyPositionRoutingOffset(offsetY);
  }

  public void onSurfaceCreated(final Context context, final Surface surface, Rect surfaceFrame, int surfaceDpi)
  {
    Assert.debug(mLocationHelper != null, "LocationHelper must be initialized before calling onSurfaceCreated");

    ++mPresentationOwner;
    Logger.d(TAG, "mSurfaceCreated = " + mSurfaceCreated);
    if (sListenerOwner != null && sListenerOwner != mHost)
    {
      // The other host is foreground. Its window must survive this late callback.
      mSurfaceAvailable = true;
      return;
    }
    mSurfaceAvailable = false;
    if (sSurfaceOwner != null)
    {
      // Transfer like a configuration change. Never overwrite a live EGL window.
      sSurfaceOwner = null;
      nativeDetachSurface(false);
    }
    if (nativeIsEngineCreated())
    {
      if (sCurrentDpi != surfaceDpi)
      {
        nativeUpdateEngineDpi(surfaceDpi);
        sCurrentDpi = surfaceDpi;

        setupWidgets(context, surfaceFrame.width(), surfaceFrame.height());
      }
      if (!nativeAttachSurface(surface))
      {
        if (mCallbackUnsupported != null)
          mCallbackUnsupported.report();
        return;
      }
      mSurfaceCreated = true;
      sSurfaceOwner = mHost;
      mSurfaceAvailable = true;
      mRequireResize = true;
      observePresentation();
      nativeResumeSurfaceRendering();
      return;
    }

    mRequireResize = false;
    setupWidgets(context, surfaceFrame.width(), surfaceFrame.height());

    final boolean firstStart = mLocationHelper.isInFirstRun();
    if (!nativeCreateEngine(surface, surfaceDpi, firstStart, mLaunchByDeepLink, Config.getVersionCode(),
                            ROMUtils.isCustomROM()))
    {
      if (mCallbackUnsupported != null)
        mCallbackUnsupported.report();
      return;
    }
    sCurrentDpi = surfaceDpi;
    mLastAppliedSurfaceWidth = surfaceFrame.width();
    mLastAppliedSurfaceHeight = surfaceFrame.height();

    if (firstStart)
      UiThread.runLater(mLocationHelper::onExitFromFirstRun);

    mSurfaceCreated = true;
    sSurfaceOwner = mHost;
    mSurfaceAvailable = true;
    observePresentation();
    if (mMapRenderingListener != null)
      mMapRenderingListener.onRenderingCreated();
    nativeResumeSurfaceRendering();
  }

  public void onSurfaceChanged(final Context context, final Surface surface, Rect surfaceFrame,
                               boolean isSurfaceCreating)
  {
    final int width = surfaceFrame.width();
    final int height = surfaceFrame.height();
    Logger.d(TAG, "mSurfaceCreated = " + mSurfaceCreated + ", size = " + width + "x" + height);
    if (sSurfaceOwner != mHost || !surface.isValid())
      return;
    if (!shouldApplySurfaceChange(mSurfaceCreated, mRequireResize, isSurfaceCreating, width, height,
                                  mLastAppliedSurfaceWidth, mLastAppliedSurfaceHeight))
      return;

    nativeSurfaceChanged(surface, width, height);
    mLastAppliedSurfaceWidth = width;
    mLastAppliedSurfaceHeight = height;

    mRequireResize = false;
    setupWidgets(context, width, height);
    nativeApplyWidgets();
    if (mMapRenderingListener != null)
      mMapRenderingListener.onRenderingRestored();
  }

  @VisibleForTesting
  static boolean shouldApplySurfaceChange(boolean surfaceCreated, boolean requireResize, boolean isSurfaceCreating,
                                          int width, int height, int lastAppliedWidth, int lastAppliedHeight)
  {
    if (!surfaceCreated || width <= 0 || height <= 0)
      return false;
    if (requireResize || !isSurfaceCreating)
      return true;
    return width != lastAppliedWidth || height != lastAppliedHeight;
  }

  public void onSurfaceDestroyed(boolean activityIsChangingConfigurations)
  {
    ++mPresentationOwner;
    mSurfaceAvailable = false;
    if (sSurfaceOwner != mHost)
      return;

    sSurfaceOwner = null;
    nativeDetachSurface(!activityIsChangingConfigurations);
    mSurfaceCreated = !nativeDestroySurfaceOnDetach();
    if (mMapRenderingListener != null)
      mMapRenderingListener.onRenderingDetached();
  }

  public void setMapRenderingListener(MapRenderingListener mapRenderingListener)
  {
    if (mMapRenderingListener == mapRenderingListener)
      return;
    mMapRenderingListener = mapRenderingListener;
    if (sListenerOwner == mHost)
    {
      if (mapRenderingListener == null)
        onStop();
      else
        onStart();
    }
  }

  public void setCallbackUnsupported(CallbackUnsupported callback)
  {
    mCallbackUnsupported = callback;
  }

  public void onCreate(boolean launchByDeeplink)
  {
    mLaunchByDeepLink = launchByDeeplink;
    mCurrentCompassOffsetX = 0;
    mCurrentCompassOffsetY = 0;
    mBottomWidgetOffsetX = 0;
    mBottomWidgetOffsetY = 0;
  }

  public void onStart()
  {
    if (sListenerOwner != null && sListenerOwner != mHost && sSurfaceOwner != mHost)
      nativeSetPresentationListener(null);
    sListenerOwner = mHost;
    nativeSetRenderingInitializationFinishedListener(mMapRenderingListener);
    observePresentation();
  }

  public void onStop()
  {
    ++mPresentationOwner;
    if (sListenerOwner != mHost)
      return;
    sListenerOwner = null;
    nativeSetPresentationListener(null);
    nativeSetRenderingInitializationFinishedListener(null);
  }

  private void observePresentation()
  {
    final MapRenderingListener listener = mMapRenderingListener;
    final long owner = ++mPresentationOwner;
    if (listener == null || sListenerOwner != mHost || sSurfaceOwner != mHost)
      return;
    boolean observed = nativeSetPresentationListener(new MapRenderingListener() {
      @Override
      public void onRenderingPresentationChanged(boolean ready, long generation)
      {
        UiThread.runLater(() -> {
          if (owner == mPresentationOwner && sListenerOwner == mHost && sSurfaceOwner == mHost
              && listener == mMapRenderingListener)
            listener.onRenderingPresentationChanged(ready, generation);
        });
      }
    });
    if (observed)
      listener.onRenderingPresentationRequired();
  }

  public void onPause()
  {
    // Pause/Resume can be called without surface creation/destroy.
    if (sSurfaceOwner == mHost)
      nativePauseSurfaceRendering();
  }

  public void onResume()
  {
    // Pause/Resume can be called without surface creation/destroy.
    if (sListenerOwner != mHost)
      onStart();
    if (sSurfaceOwner == mHost)
      nativeResumeSurfaceRendering();
  }

  public boolean isContextCreated()
  {
    return mSurfaceCreated && (sSurfaceOwner == null || sSurfaceOwner == mHost);
  }

  boolean needsSurfaceRestore()
  {
    return mSurfaceAvailable && sSurfaceOwner != mHost;
  }

  boolean hasReadySurface()
  {
    // A Vulkan context can outlive its surface. Reattachment also needs a valid resize.
    return sSurfaceOwner == mHost && !mRequireResize;
  }

  int getLastAppliedSurfaceWidth()
  {
    return mLastAppliedSurfaceWidth;
  }

  int getLastAppliedSurfaceHeight()
  {
    return mLastAppliedSurfaceHeight;
  }

  public static void onScroll(double distanceX, double distanceY)
  {
    Map.nativeOnScroll(distanceX, distanceY);
  }

  public static void zoomIn()
  {
    nativeScalePlus();
  }

  public static void zoomOut()
  {
    nativeScaleMinus();
  }

  public static void onScale(double factor, double focusX, double focusY, boolean isAnim)
  {
    nativeOnScale(factor, focusX, focusY, isAnim);
  }

  public static void onTouch(int actionType, MotionEvent event, int pointerIndex)
  {
    if (event.getPointerCount() == 1)
    {
      nativeOnTouch(actionType, event.getPointerId(0), event.getX(), event.getY(), Map.INVALID_TOUCH_ID, 0, 0, 0);
    }
    else
    {
      nativeOnTouch(actionType, event.getPointerId(0), event.getX(0), event.getY(0), event.getPointerId(1),
                    event.getX(1), event.getY(1), pointerIndex);
    }
  }

  public static void onClick(float x, float y)
  {
    nativeOnTouch(NATIVE_ACTION_DOWN, 0, x, y, Map.INVALID_TOUCH_ID, 0, 0, 0);
    nativeOnTouch(NATIVE_ACTION_UP, 0, x, y, Map.INVALID_TOUCH_ID, 0, 0, 0);
  }

  public static boolean isEngineCreated()
  {
    return nativeIsEngineCreated();
  }

  public static void executeMapApiRequest()
  {
    nativeExecuteMapApiRequest();
  }

  public DisplayType getDisplayType()
  {
    return mDisplayType;
  }

  private void setupWidgets(final Context context, int width, int height)
  {
    mHeight = height;
    mWidth = width;

    nativeCleanWidgets();
    setupBottomWidgets(context);
    if (mDisplayType == DisplayType.Device)
    {
      nativeSetupWidget(WIDGET_SCALE_FPS_LABEL, Utils.dimen(context, R.dimen.margin_base),
                        Utils.dimen(context, R.dimen.margin_base) * 2, ANCHOR_LEFT_TOP);
      updateCompassOffset(context, mCurrentCompassOffsetX, mCurrentCompassOffsetY, false);
    }
    else
    {
      nativeSetupWidget(WIDGET_SCALE_FPS_LABEL, (float) mWidth / 2 + Utils.dimen(context, R.dimen.margin_base) * 2,
                        Utils.dimen(context, R.dimen.margin_base), ANCHOR_LEFT_TOP);
      updateCompassOffset(context, mWidth, mCurrentCompassOffsetY, false);
    }
  }

  private void setupBottomWidgets(final Context context)
  {
    // Publish the ruler and attribution together with the rest of the layout.
    final int margin = Utils.dimen(context, R.dimen.margin_ruler);
    final int x = margin + mBottomWidgetOffsetX;
    final int y = mHeight - margin - mBottomWidgetOffsetY;
    final int additionalOffset = Utils.dimen(context, R.dimen.ruler_additional_offset);
    nativeSetupWidget(WIDGET_RULER, x, y - additionalOffset, ANCHOR_LEFT_BOTTOM);
    nativeSetupWidget(WIDGET_COPYRIGHT, x, y, ANCHOR_LEFT_BOTTOM);
  }

  // Engine
  private static native boolean nativeCreateEngine(Surface surface, int density, boolean firstLaunch,
                                                   boolean isLaunchByDeepLink, int appVersionCode, boolean isCustomROM);

  private static native boolean nativeIsEngineCreated();

  private static native void nativeUpdateEngineDpi(int dpi);

  private static native void nativeSetRenderingInitializationFinishedListener(@Nullable MapRenderingListener listener);

  private static native void nativeExecuteMapApiRequest();

  // Surface
  private static native boolean nativeAttachSurface(Surface surface);

  private static native boolean nativeSetPresentationListener(@Nullable MapRenderingListener listener);

  private static native void nativeDetachSurface(boolean destroySurface);

  private static native void nativeSurfaceChanged(Surface surface, int w, int h);

  private static native boolean nativeDestroySurfaceOnDetach();

  private static native void nativePauseSurfaceRendering();

  private static native void nativeResumeSurfaceRendering();

  // Widgets
  private static native void nativeApplyWidgets();

  private static native void nativeCleanWidgets();

  private static native void nativeUpdateMyPositionRoutingOffset(int offsetY);

  private static native void nativeSetupWidget(int widget, float x, float y, int anchor);

  private static native void nativeCompassUpdated(double north, boolean forceRedraw);

  // Events
  private static native void nativeScalePlus();

  private static native void nativeScaleMinus();

  private static native void nativeOnScroll(double distanceX, double distanceY);

  private static native void nativeOnScale(double factor, double focusX, double focusY, boolean isAnim);

  private static native void nativeOnTouch(int actionType, int id1, float x1, float y1, int id2, float x2, float y2,
                                           int maskedPointer);
}

package app.organicmaps.widget.menu;

import android.graphics.drawable.Drawable;
import android.location.Location;
import android.util.Pair;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.ImageView;
import android.widget.TextView;
import androidx.annotation.NonNull;
import androidx.appcompat.app.AppCompatActivity;
import androidx.core.content.ContextCompat;
import androidx.core.os.ConfigurationCompat;
import androidx.core.view.ViewCompat;
import androidx.core.view.WindowInsetsCompat;
import androidx.lifecycle.DefaultLifecycleObserver;
import androidx.lifecycle.LifecycleOwner;
import app.organicmaps.BuildConfig;
import app.organicmaps.MwmApplication;
import app.organicmaps.R;
import app.organicmaps.incar.InCarActionMenu;
import app.organicmaps.incar.InCarRouteSummaryPolicy;
import app.organicmaps.sdk.routing.RoutingInfo;
import app.organicmaps.sdk.sound.TtsPlayer;
import app.organicmaps.sdk.util.StringUtils;
import app.organicmaps.util.Graphics;
import app.organicmaps.util.ThemeUtils;
import app.organicmaps.util.UiUtils;
import com.google.android.material.bottomsheet.BottomSheetBehavior;
import com.google.android.material.progressindicator.LinearProgressIndicator;
import java.time.LocalTime;
import java.time.format.DateTimeFormatter;
import java.util.Arrays;
import java.util.concurrent.TimeUnit;

public class NavMenu implements DefaultLifecycleObserver
{
  private final BottomSheetBehavior<View> mNavBottomSheetBehavior;
  private final View mBottomSheetBackground;
  private final View mHeaderFrame;

  private final ImageView mTts;
  private final View mSpeedViewContainer;
  private final TextView mSpeedValue;
  private final TextView mSpeedUnits;
  private final TextView mTimeHourValue;
  private final TextView mTimeHourUnits;
  private final TextView mTimeMinuteValue;
  private final TextView mTimeMinuteUnits;
  private final TextView mTimeEstimate;
  private final TextView mDistanceValue;
  private final TextView mDistanceUnits;
  private final LinearProgressIndicator mRouteProgress;

  private final AppCompatActivity mActivity;
  private final NavMenuListener mNavMenuListener;
  private final Runnable mTtsStateListener = this::refreshTts;

  private int currentPeekHeight = 0;
  private Boolean mFooterControlsOnLeft;

  public interface OnMenuSizeChangedListener
  {
    void OnMenuSizeChange();
  }

  private final OnMenuSizeChangedListener mOnMenuSizeChangedListener;

  public NavMenu(AppCompatActivity activity, NavMenuListener navMenuListener,
                 OnMenuSizeChangedListener onMenuSizeChangedListener)
  {
    mActivity = activity;
    mNavMenuListener = navMenuListener;
    final View bottomFrame = mActivity.findViewById(R.id.nav_bottom_frame);
    mHeaderFrame = bottomFrame.findViewById(R.id.line_frame);
    mOnMenuSizeChangedListener = onMenuSizeChangedListener;
    mHeaderFrame.setOnClickListener(v -> toggleNavMenu());
    mHeaderFrame.addOnLayoutChangeListener((view, i, i1, i2, i3, i4, i5, i6, i7) -> setPeekHeight());
    mNavBottomSheetBehavior = BottomSheetBehavior.from(mActivity.findViewById(R.id.nav_bottom_sheet));
    mBottomSheetBackground = mActivity.findViewById(R.id.nav_bottom_sheet_background);
    mBottomSheetBackground.setOnClickListener(v -> collapseNavBottomSheet());
    mBottomSheetBackground.setVisibility(View.GONE);
    mBottomSheetBackground.setAlpha(0);
    mNavBottomSheetBehavior.addBottomSheetCallback(new BottomSheetBehavior.BottomSheetCallback() {
      @Override
      public void onStateChanged(@NonNull View bottomSheet, int newState)
      {
        if (newState == BottomSheetBehavior.STATE_COLLAPSED || newState == BottomSheetBehavior.STATE_HIDDEN)
        {
          mBottomSheetBackground.setVisibility(View.GONE);
          mBottomSheetBackground.setAlpha(0);
        }
        else
        {
          mBottomSheetBackground.setVisibility(View.VISIBLE);
        }
      }

      @Override
      public void onSlide(@NonNull View bottomSheet, float slideOffset)
      {
        mBottomSheetBackground.setAlpha(slideOffset);
      }
    });

    if (BuildConfig.IS_IN_CAR)
    {
      // InCar has one fixed navigation row; the map remains visible through the bounded surface alpha.
      mNavBottomSheetBehavior.setDraggable(false);
      mHeaderFrame.setOnClickListener(null);
      final View navBottomSheet = mActivity.findViewById(R.id.nav_bottom_sheet);
      final Drawable background = navBottomSheet.getBackground();
      if (background != null)
      {
        final Drawable mutableBackground = background.mutate();
        mutableBackground.setAlpha(mActivity.getResources().getInteger(R.integer.in_car_nav_surface_alpha));
        navBottomSheet.setBackground(mutableBackground);
      }
      final View more = bottomFrame.findViewById(R.id.nav_more);
      if (more != null)
        more.setOnClickListener(this::showInCarMoreMenu);
    }

    if (BuildConfig.IS_IN_CAR)
    {
      final View parent = (View) mActivity.findViewById(R.id.nav_bottom_sheet).getParent();
      parent.addOnLayoutChangeListener((v, l, t, r, b, ol, ot, or, ob) -> updateInCarFooterWidth());
    }

    // Bottom frame.
    mSpeedViewContainer = bottomFrame.findViewById(R.id.speed_view_container);
    mSpeedValue = bottomFrame.findViewById(R.id.speed_value);
    mSpeedUnits = bottomFrame.findViewById(R.id.speed_dimen);
    mTimeHourValue = bottomFrame.findViewById(R.id.time_hour_value);
    mTimeHourUnits = bottomFrame.findViewById(R.id.time_hour_dimen);
    mTimeMinuteValue = bottomFrame.findViewById(R.id.time_minute_value);
    mTimeMinuteUnits = bottomFrame.findViewById(R.id.time_minute_dimen);
    mTimeEstimate = bottomFrame.findViewById(R.id.time_estimate);
    mDistanceValue = bottomFrame.findViewById(R.id.distance_value);
    mDistanceUnits = bottomFrame.findViewById(R.id.distance_dimen);
    mRouteProgress = bottomFrame.findViewById(R.id.navigation_progress);

    // Existing controls remain the functional authority. InCar exposes TTS and Settings through
    // More while reusing these same callbacks; Stop remains the existing cancellation path.
    final ImageView settings = bottomFrame.findViewById(R.id.settings);
    settings.setOnClickListener(v -> onSettingsClicked());
    mTts = bottomFrame.findViewById(R.id.tts_volume);
    mTts.setOnClickListener(v -> onTtsClicked());
    final Button stop = bottomFrame.findViewById(R.id.stop);
    stop.setOnClickListener(v -> onStopClicked());
    UiUtils.updateRedButton(stop);

    TtsPlayer.addStateChangedListener(mTtsStateListener);
    mActivity.getLifecycle().addObserver(this);
  }

  @Override
  public void onDestroy(@NonNull LifecycleOwner owner)
  {
    TtsPlayer.removeStateChangedListener(mTtsStateListener);
  }

  private void showInCarMoreMenu(@NonNull View anchor)
  {
    if (mActivity instanceof app.organicmaps.MwmActivity map)
      map.cancelInCarNavigationCountdown();
    final TtsPlayer.State voice = TtsPlayer.getState();
    final int voiceAction = switch (voice)
    {
      case READY_OFF -> R.string.in_car_navigation_voice_on;
      case READY_ON -> R.string.in_car_navigation_voice_off;
      default -> R.string.pref_tts_enable_title;
    };
    InCarActionMenu.show(
        anchor,
        Arrays.asList(mActivity.getString(voiceAction), mActivity.getString(R.string.in_car_navigation_add_stop),
                      mActivity.getString(R.string.settings)),
        position -> {
          if (position == 0)
            applyVoiceAction(voice);
          else if (position == 1 && mActivity instanceof app.organicmaps.MwmActivity map)
            map.addInCarNavigationStop();
          else if (position == 2)
            onSettingsClicked();
        });
  }

  private void applyVoiceAction(@NonNull TtsPlayer.State displayed)
  {
    // A late engine callback must never turn a displayed enable action into a mute.
    if (!displayed.isReady() || !TtsPlayer.getState().isReady())
    {
      mNavMenuListener.onTtsVoiceSettingsClicked();
      return;
    }
    TtsPlayer.setEnabled(displayed == TtsPlayer.State.READY_OFF);
  }

  private void onStopClicked()
  {
    if (mActivity instanceof app.organicmaps.MwmActivity map)
      map.cancelInCarNavigationCountdown();
    mNavMenuListener.onStopClicked();
  }

  private void onSettingsClicked()
  {
    if (mActivity instanceof app.organicmaps.MwmActivity map)
      map.cancelInCarNavigationCountdown();
    mNavMenuListener.onSettingsClicked();
  }

  private void onTtsClicked()
  {
    if (mActivity instanceof app.organicmaps.MwmActivity map)
      map.cancelInCarNavigationCountdown();
    switch (TtsPlayer.getState())
    {
    case INITIALIZING: return;
    case UNAVAILABLE:
    case NEEDS_LANGUAGE: mNavMenuListener.onTtsVoiceSettingsClicked(); return;
    case READY_ON:
    case READY_OFF: TtsPlayer.setEnabled(!TtsPlayer.isEnabled()); return;
    default: return;
    }
  }

  private void toggleNavMenu()
  {
    if (getBottomSheetState() == BottomSheetBehavior.STATE_EXPANDED)
      collapseNavBottomSheet();
    else
      expandNavBottomSheet();
  }

  public void setPeekHeight()
  {
    final int headerHeight = mHeaderFrame.getHeight();
    if (currentPeekHeight != headerHeight)
    {
      currentPeekHeight = headerHeight;
      mNavBottomSheetBehavior.setPeekHeight(currentPeekHeight);
      mOnMenuSizeChangedListener.OnMenuSizeChange();
    }
  }

  public void collapseNavBottomSheet()
  {
    mNavBottomSheetBehavior.setState(BottomSheetBehavior.STATE_COLLAPSED);
  }

  public void expandNavBottomSheet()
  {
    if (!BuildConfig.IS_IN_CAR)
      mNavBottomSheetBehavior.setState(BottomSheetBehavior.STATE_EXPANDED);
  }

  public int getBottomSheetState()
  {
    return mNavBottomSheetBehavior.getState();
  }

  public void refreshTts()
  {
    final Drawable icon;
    switch (TtsPlayer.getState())
    {
    case READY_ON:
      icon = Graphics.tint(mActivity, R.drawable.ic_voice_on, androidx.appcompat.R.attr.colorAccent);
      break;
    case READY_OFF: icon = Graphics.tint(mActivity, R.drawable.ic_voice_off); break;
    case INITIALIZING:
    case UNAVAILABLE:
    case NEEDS_LANGUAGE:
    default: icon = Graphics.tint(mActivity, R.drawable.ic_voice_off, R.attr.iconTintDisabled); break;
    }
    mTts.setImageDrawable(icon);
  }

  private void updateTime(int seconds)
  {
    updateTimeLeft(seconds);
    if (!BuildConfig.IS_IN_CAR)
      updateTimeEstimate(seconds);
  }

  private void updateTimeLeft(int seconds)
  {
    if (BuildConfig.IS_IN_CAR)
    {
      mTimeMinuteValue.setText(InCarRouteSummaryPolicy.duration(
          seconds, mActivity.getString(R.string.minute), mActivity.getString(R.string.hour),
          mActivity.getString(R.string.day),
          ConfigurationCompat.getLocales(mActivity.getResources().getConfiguration()).get(0)));
      return;
    }
    final long hours = TimeUnit.SECONDS.toHours(seconds);
    final long minutes = TimeUnit.SECONDS.toMinutes(seconds) % 60;
    mTimeMinuteValue.setText(String.valueOf(minutes));
    final String min = mActivity.getResources().getString(R.string.minute);
    mTimeMinuteUnits.setText(min);
    if (hours == 0)
    {
      UiUtils.hide(mTimeHourUnits, mTimeHourValue);
      return;
    }
    UiUtils.setTextAndShow(mTimeHourValue, String.valueOf(hours));
    final String hour = mActivity.getResources().getString(R.string.hour);
    UiUtils.setTextAndShow(mTimeHourUnits, hour);
  }

  private void updateTimeEstimate(int seconds)
  {
    final String format =
        android.text.format.DateFormat.is24HourFormat(mTimeMinuteValue.getContext()) ? "HH:mm" : "h:mm a";
    final LocalTime localTime = LocalTime.now().plusSeconds(seconds);
    mTimeEstimate.setText(localTime.format(DateTimeFormatter.ofPattern(format)));
  }

  private void updateSpeedView(@NonNull RoutingInfo info)
  {
    final Location last = MwmApplication.from(mActivity).getLocationHelper().getSavedLocation();
    if (last == null)
      return;

    final Pair<String, String> speedAndUnits = StringUtils.nativeFormatSpeedAndUnits(last.getSpeed());
    mSpeedValue.setText(speedAndUnits.first);

    if (info.speedLimitMps > 0.0 && last.getSpeed() > info.speedLimitMps)
    {
      if (info.isSpeedCamLimitExceeded())
        mSpeedValue.setTextColor(ContextCompat.getColor(mActivity, R.color.white_primary));
      else
        mSpeedValue.setTextColor(ContextCompat.getColor(mActivity, R.color.base_red));
    }
    else
      mSpeedValue.setTextColor(ThemeUtils.getColor(mActivity, android.R.attr.textColorPrimary));

    mSpeedUnits.setText(speedAndUnits.second);
    mSpeedViewContainer.setActivated(info.isSpeedCamLimitExceeded());
  }

  public void update(@NonNull RoutingInfo info)
  {
    updateSpeedView(info);
    updateTime(info.totalTimeInSeconds);
    final String units = info.distToTarget.getUnitsStr(mActivity.getApplicationContext());
    if (BuildConfig.IS_IN_CAR)
      mDistanceValue.setText(InCarRouteSummaryPolicy.distance(info.distToTarget.mDistanceStr, units));
    else
    {
      mDistanceValue.setText(info.distToTarget.mDistanceStr);
      mDistanceUnits.setText(units);
    }
    updateInCarFooterWidth();
    compactInCarExpressions();
    mRouteProgress.setProgressCompat((int) info.completionPercent, true);
  }

  private void compactInCarExpressions()
  {
    if (!BuildConfig.IS_IN_CAR)
      return;
    // Wait for current width/weights to settle; no timer or repeated action dispatch is involved.
    mHeaderFrame.post(() -> {
      for (TextView value : new TextView[] {mDistanceValue, mTimeMinuteValue})
      {
        final android.graphics.Paint minimum = new android.graphics.Paint(value.getPaint());
        minimum.setTextSize(18 * mActivity.getResources().getDisplayMetrics().scaledDensity);
        final int available = value.getWidth() - value.getPaddingLeft() - value.getPaddingRight();
        if (available > 0 && minimum.measureText(value.getText().toString()) > available)
          value.setText(InCarRouteSummaryPolicy.compactExpression(value.getText()));
      }
    });
  }

  private void updateInCarFooterWidth()
  {
    if (!BuildConfig.IS_IN_CAR || mDistanceValue == null || mTimeMinuteValue == null)
      return;
    final View footer = mActivity.findViewById(R.id.nav_bottom_sheet);
    final View parent = (View) footer.getParent();
    if (parent.getWidth() <= 0)
      return;
    final float density = mActivity.getResources().getDisplayMetrics().density;
    final android.graphics.Paint text = new android.graphics.Paint(mDistanceValue.getPaint());
    text.setTextSize(30 * mActivity.getResources().getDisplayMetrics().scaledDensity);
    final float distanceWidth = text.measureText(mDistanceValue.getText().toString());
    final float timeWidth = text.measureText(mTimeMinuteValue.getText().toString());
    final WindowInsetsCompat insets = ViewCompat.getRootWindowInsets(parent);
    final androidx.core.graphics.Insets safe =
        insets == null
            ? androidx.core.graphics.Insets.NONE
            : insets.getInsets(WindowInsetsCompat.Type.systemBars() | WindowInsetsCompat.Type.displayCutout());
    final int available =
        parent.getWidth() - safe.left - safe.right - parent.getPaddingLeft() - parent.getPaddingRight();
    final int desired = Math.round(
        InCarRouteSummaryPolicy.footerWidth(available / density, distanceWidth / density, timeWidth / density)
        * density);
    final boolean controlsOnLeft = app.organicmaps.incar.InCarSettingsStore.controlsOnLeft(mActivity);
    if (mFooterControlsOnLeft == null || mFooterControlsOnLeft != controlsOnLeft)
    {
      mFooterControlsOnLeft = controlsOnLeft;
      app.organicmaps.incar.InCarControlPositionPolicy.apply(footer, controlsOnLeft);
    }
    final ViewGroup.LayoutParams params = footer.getLayoutParams();
    final int width = Math.max(1, Math.min(available, desired));
    if (params.width != width)
    {
      params.width = width;
      footer.setLayoutParams(params);
    }
    if (mDistanceValue.getLayoutParams() instanceof android.widget.LinearLayout.LayoutParams distanceParams
        && mTimeMinuteValue.getLayoutParams() instanceof android.widget.LinearLayout.LayoutParams timeParams)
    {
      final float sum = Math.max(1, distanceWidth + timeWidth);
      final float share = Math.max(0.30f, Math.min(0.55f, distanceWidth / sum));
      if (Math.abs(distanceParams.weight - share) > 0.01f)
      {
        distanceParams.weight = share;
        timeParams.weight = 1 - share;
        mDistanceValue.setLayoutParams(distanceParams);
        mTimeMinuteValue.setLayoutParams(timeParams);
      }
    }
  }

  public interface NavMenuListener
  {
    void onStopClicked();

    void onSettingsClicked();

    void onTtsVoiceSettingsClicked();
  }
}

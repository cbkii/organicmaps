package app.organicmaps.incar;

import android.content.Context;
import android.util.AttributeSet;
import android.view.Gravity;
import android.view.View;
import android.widget.FrameLayout;
import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.core.content.ContextCompat;
import androidx.core.graphics.Insets;
import app.organicmaps.R;

/** Passive viewport paint; speed validity and hysteresis belong exclusively to the existing controller. */
public final class InCarSpeedWarningView extends View
{
  public InCarSpeedWarningView(@NonNull Context context, @Nullable AttributeSet attrs)
  {
    super(context, attrs);
    setClickable(false);
    setFocusable(false);
    setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
    setVisibility(GONE);
  }

  public void render(boolean active, @NonNull InCarSpeedDisplayPolicy.Severity severity)
  {
    final boolean red = severity == InCarSpeedDisplayPolicy.Severity.SEVERE;
    setBackgroundColor(ContextCompat.getColor(getContext(), red ? R.color.in_car_speed_edge_warning_red
                                                               : R.color.in_car_speed_edge_warning_orange));
    setAlpha(InCarSettingsStore.stripOpacity(getContext(), red) / 100f);
    setVisibility(active && severity != InCarSpeedDisplayPolicy.Severity.NORMAL ? VISIBLE : GONE);
  }

  public void updateGeometry(int circleSizePx, boolean controlsOnLeft, @NonNull Insets safe)
  {
    final FrameLayout.LayoutParams params = (FrameLayout.LayoutParams) getLayoutParams();
    final int width =
        circleSizePx + getResources().getDimensionPixelSize(R.dimen.in_car_speed_edge_warning_extra_width);
    // RHD puts the controls on the left and the driver on the right. Use a physical edge in RTL too.
    final int gravity = (controlsOnLeft ? Gravity.RIGHT : Gravity.LEFT) | Gravity.TOP;
    if (params.width == width && params.gravity == gravity && params.leftMargin == safe.left
        && params.topMargin == safe.top && params.rightMargin == safe.right && params.bottomMargin == safe.bottom)
      return;
    params.width = width;
    params.gravity = gravity;
    params.setMargins(safe.left, safe.top, safe.right, safe.bottom);
    setLayoutParams(params);
  }
}

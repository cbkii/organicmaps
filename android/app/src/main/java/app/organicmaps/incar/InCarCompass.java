package app.organicmaps.incar;

import android.graphics.Rect;
import android.view.View;
import android.view.ViewTreeObserver;
import androidx.annotation.NonNull;
import androidx.core.graphics.Insets;
import androidx.core.view.ViewCompat;
import androidx.core.view.WindowInsetsCompat;
import androidx.lifecycle.DefaultLifecycleObserver;
import androidx.lifecycle.LifecycleOwner;
import androidx.lifecycle.LiveData;
import app.organicmaps.MwmActivity;
import app.organicmaps.R;
import app.organicmaps.sdk.Framework;

/** Physical bottom-right of the usable map, independent of routing, GPS and driving view. */
public final class InCarCompass
    implements DefaultLifecycleObserver, ViewTreeObserver.OnGlobalLayoutListener, ViewTreeObserver.OnPreDrawListener
{
  // The renderer is shared across activity recreation. Only the active observers own its callback.
  private static final LiveData<Float> ROTATION = new LiveData<>() {
    @Override
    protected void onActive()
    {
      Framework.nativeSetMapRotationListener(radians -> setValue((float) Math.toDegrees(radians)));
    }

    @Override
    protected void onInactive()
    {
      Framework.nativeSetMapRotationListener(null);
    }
  };

  private static final int[] CONTROLS = {R.id.nav_bottom_frame,
                                         R.id.routing_bottom_buttons,
                                         R.id.routing_sheet_frame,
                                         R.id.pp__preview,
                                         R.id.toolbar,
                                         R.id.in_car_browsing_controls,
                                         R.id.zoom_buttons_container,
                                         R.id.in_car_quick_destinations_container,
                                         R.id.in_car_driving_speed_cluster,
                                         R.id.nav_next_turn_container};
  private final View[] mControls = new View[CONTROLS.length];
  private final Rect mBounds = new Rect();
  private final Rect mTarget = new Rect();
  private final Rect mOccupied = new Rect();
  private final View mRoot;
  private final View mCompass;
  private final int mGap;
  private Insets mSafe = Insets.NONE;

  public static void attach(@NonNull MwmActivity activity)
  {
    final InCarCompass compass = new InCarCompass(activity);
    activity.getLifecycle().addObserver(compass);
    ROTATION.observe(activity, compass.mCompass::setRotation);
  }

  private InCarCompass(@NonNull MwmActivity activity)
  {
    mRoot = activity.findViewById(R.id.coordinator);
    mCompass = activity.findViewById(R.id.in_car_compass);
    mGap = activity.getResources().getDimensionPixelSize(R.dimen.margin_base);
    mCompass.setVisibility(View.VISIBLE);
    mCompass.setOnClickListener(view -> Framework.nativeTapCompass());
    ViewCompat.setOnApplyWindowInsetsListener(mCompass, (view, insets) -> {
      mSafe = insets.getInsets(WindowInsetsCompat.Type.systemBars() | WindowInsetsCompat.Type.displayCutout());
      return insets;
    });
    ViewCompat.requestApplyInsets(mCompass);
  }

  @Override
  public void onStart(@NonNull LifecycleOwner owner)
  {
    onGlobalLayout();
    mRoot.getViewTreeObserver().addOnGlobalLayoutListener(this);
    mRoot.getViewTreeObserver().addOnPreDrawListener(this);
  }

  @Override
  public void onStop(@NonNull LifecycleOwner owner)
  {
    mRoot.getViewTreeObserver().removeOnGlobalLayoutListener(this);
    mRoot.getViewTreeObserver().removeOnPreDrawListener(this);
  }

  @Override
  public void onGlobalLayout()
  {
    // Fragments swap the controls on route transitions. Keep lookups out of the draw path.
    for (int i = 0; i < CONTROLS.length; ++i)
    {
      mControls[i] = mRoot.findViewById(CONTROLS[i]);
      // The normal full-width bottom wrapper is transparent outside the actual button group.
      if (CONTROLS[i] == R.id.in_car_browsing_controls && mControls[i] == null)
        mControls[i] = mRoot.findViewById(R.id.map_buttons_bottom);
    }
  }

  @Override
  public boolean onPreDraw()
  {
    if (mCompass.getWidth() == 0 || !mRoot.getGlobalVisibleRect(mBounds))
      return true;
    final int right = mBounds.right - mSafe.right - mGap;
    final int bottom = mBounds.bottom - mSafe.bottom - mGap;
    mTarget.set(right - mCompass.getWidth(), bottom - mCompass.getHeight(), right, bottom);
    mBounds.inset(mGap, mGap);
    mBounds.left += mSafe.left;
    mBounds.top += mSafe.top;
    for (View control : mControls)
    {
      if (control != null && control.isShown() && control.getGlobalVisibleRect(mOccupied))
        avoidControl(mTarget, mBounds, mOccupied, mGap);
    }
    mCompass.setTranslationX(mTarget.right - mBounds.right - mGap);
    mCompass.setTranslationY(mTarget.bottom - mBounds.bottom - mGap);
    return true;
  }

  static void avoidControl(@NonNull Rect target, @NonNull Rect bounds, @NonNull Rect control, int gap)
  {
    if (!Rect.intersects(target, control))
      return;
    // Sit above a footer or just inside a right-hand rail. Use measured window pixels throughout.
    final int up = control.top - gap - target.bottom;
    final int left = control.left - gap - target.right;
    final boolean fitsAbove = target.top + up >= bounds.top;
    final boolean fitsLeft = target.left + left >= bounds.left;
    if (fitsAbove && (!fitsLeft || control.width() >= control.height()))
      target.offset(0, up);
    else if (fitsLeft)
      target.offset(left, 0);
  }
}

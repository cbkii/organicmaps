package app.organicmaps;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import java.util.LinkedHashSet;

/** Process-owned, main-thread completion of map registration and routing initialization. */
final class MapRegistration
{
  private boolean mReady;
  @NonNull
  private final LinkedHashSet<Runnable> mWaiting = new LinkedHashSet<>();

  boolean isReady()
  {
    return mReady;
  }

  /** True if the caller must wait. A service may start initialization without a UI callback. */
  boolean await(@Nullable Runnable callback)
  {
    if (mReady)
      return false;
    if (callback != null)
      mWaiting.add(callback);
    return true;
  }

  void remove(@NonNull Runnable callback)
  {
    mWaiting.remove(callback);
  }

  void complete()
  {
    mReady = true;
    // A handoff can synchronously retire another owner.
    while (!mWaiting.isEmpty())
    {
      final Runnable next = mWaiting.iterator().next();
      mWaiting.remove(next);
      next.run();
    }
  }
}

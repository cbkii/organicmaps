package app.organicmaps.settings;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.res.Configuration;
import android.content.res.Resources;
import android.os.Bundle;
import android.speech.tts.TextToSpeech;
import android.text.Spannable;
import android.text.SpannableString;
import android.text.style.ClickableSpan;
import android.text.style.ForegroundColorSpan;
import android.view.View;
import android.widget.Toast;
import androidx.activity.result.ActivityResultLauncher;
import androidx.activity.result.contract.ActivityResultContracts;
import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.annotation.StringRes;
import androidx.core.content.ContextCompat;
import androidx.preference.ListPreference;
import androidx.preference.Preference;
import androidx.preference.SeekBarPreference;
import androidx.preference.TwoStatePreference;
import app.organicmaps.BuildConfig;
import app.organicmaps.R;
import app.organicmaps.sdk.Framework;
import app.organicmaps.sdk.settings.SpeedCameraMode;
import app.organicmaps.sdk.sound.LanguageData;
import app.organicmaps.sdk.sound.MediaPlayerWrapper;
import app.organicmaps.sdk.sound.TtsPlayer;
import app.organicmaps.sdk.util.Config;
import app.organicmaps.util.UiUtils;
import app.organicmaps.util.Utils;
import java.util.Arrays;
import java.util.Collections;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.function.Consumer;

public class VoiceInstructionsSettingsFragment extends BaseXmlSettingsFragment
{
  @NonNull
  @SuppressWarnings("NotNullFieldNotInitialized")
  private TwoStatePreference mTtsPrefEnabled;
  @NonNull
  @SuppressWarnings("NotNullFieldNotInitialized")
  private ListPreference mTtsPrefLanguages;
  @NonNull
  @SuppressWarnings("NotNullFieldNotInitialized")
  private SeekBarPreference mTtsVolume;
  @NonNull
  @SuppressWarnings("NotNullFieldNotInitialized")
  private TwoStatePreference mTtsPrefStreetNames;
  @NonNull
  @SuppressWarnings("NotNullFieldNotInitialized")
  private ListPreference mPrefLanguages;
  @NonNull
  @SuppressWarnings("NotNullFieldNotInitialized")
  private Preference mTtsLangInfo;
  @NonNull
  @SuppressWarnings("NotNullFieldNotInitialized")
  private Preference mTtsVoiceTest;

  private List<String> mTtsTestStringArray;
  private int mTestStringIndex;
  @Nullable
  private MediaPlayerWrapper mTestPlayer;
  private boolean mTestEnablesVoice;
  private final Consumer<TtsPlayer.TestResult> mTestResult = this::onTestResult;
  private final Runnable mVoiceReady = this::onVoiceReady;

  @NonNull
  private final Map<String, LanguageData> mLanguages = new HashMap<>();
  private LanguageData mCurrentLanguage;
  private String mSelectedLanguage;

  private final ActivityResultLauncher<Intent> startInstallDataIntentForResult =
      registerForActivityResult(new ActivityResultContracts.StartActivityForResult(), activityResult -> {
        if (activityResult.getResultCode() == Activity.RESULT_OK)
        {
          onInstallDataResult();
        }
      });

  private final Preference.OnPreferenceChangeListener mEnabledListener = (preference, newValue) ->
  {
    final boolean set = (Boolean) newValue;
    if (!set)
    {
      TtsPlayer.setEnabled(false);
      showVoiceControls(false);
      return true;
    }

    if (mCurrentLanguage == null || !mCurrentLanguage.downloaded || !TtsPlayer.getState().isReady())
      return false;
    TtsPlayer.setEnabled(true);
    showVoiceControls(true);
    return true;
  };

  private final Preference.OnPreferenceChangeListener mLangListener = (preference, newValue) ->
  {
    if (newValue == null)
      return false;

    mSelectedLanguage = (String) newValue;
    final LanguageData lang = mLanguages.get(mSelectedLanguage);
    if (lang == null)
      return false;

    if (lang.downloaded)
      setLanguage(lang);
    else
      UiUtils.startActivityForResult(startInstallDataIntentForResult,
                                     new Intent(TextToSpeech.Engine.ACTION_INSTALL_TTS_DATA));

    return false;
  };

  private final Preference.OnPreferenceChangeListener mStreetNameListener = (preference, newValue) ->
  {
    boolean set = (Boolean) newValue;
    Config.TTS.setAnnounceStreets(set);

    return true;
  };

  @Override
  protected int getXmlResources()
  {
    return R.xml.prefs_voice_instructions;
  }

  @Override
  public void onViewCreated(@NonNull View view, @Nullable Bundle savedInstanceState)
  {
    super.onViewCreated(view, savedInstanceState);

    mTtsPrefEnabled = getPreference(getString(R.string.pref_tts_enabled));
    mTtsPrefLanguages = getPreference(getString(R.string.pref_tts_language));
    mTtsPrefStreetNames = getPreference(getString(R.string.pref_tts_street_names));
    mTtsLangInfo = getPreference(getString(R.string.pref_tts_info));

    Preference mTtsOpenSystemSettings = getPreference(getString(R.string.pref_tts_open_system_settings));
    mTtsOpenSystemSettings.setOnPreferenceClickListener(pref -> {
      try
      {
        final Intent intent =
            new Intent().setAction("com.android.settings.TTS_SETTINGS").setFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        startActivity(intent);
        return true;
      }
      catch (ActivityNotFoundException e)
      {
        CharSequence noTtsSettingString = getString(R.string.pref_tts_no_system_tts);
        Toast.makeText(super.getSettingsActivity(), noTtsSettingString, Toast.LENGTH_LONG).show();
        return false;
      }
    });

    if (BuildConfig.IS_IN_CAR)
    {
      final Preference tone = getPreference(getString(R.string.pref_in_car_test_tone));
      tone.setVisible(true);
      tone.setOnPreferenceClickListener(pref -> {
        if (mTestPlayer == null)
          mTestPlayer = new MediaPlayerWrapper(requireContext());
        mTestPlayer.playback(R.raw.in_car_tts_fallback);
        return true;
      });
    }

    mTtsVoiceTest = getPreference(getString(R.string.pref_tts_test_voice));
    mTtsVoiceTest.setOnPreferenceClickListener(pref -> {
      if (mTtsTestStringArray == null || mTtsTestStringArray.isEmpty() || !TtsPlayer.getState().isReady())
        return false;
      // Only the explicitly labelled action can clear a persisted mute.
      if (mTestEnablesVoice)
      {
        TtsPlayer.setEnabled(true);
        mTtsPrefEnabled.setChecked(true);
        showVoiceControls(true);
      }
      if (!TtsPlayer.isEnabled())
        return false;

      if (BuildConfig.IS_IN_CAR)
      {
        TtsPlayer.INSTANCE.testVoice(mTtsTestStringArray.get(0), mTestResult);
        return true;
      }

      Utils.showSnackbar(view, getString(R.string.pref_tts_playing_test_voice));
      TtsPlayer.INSTANCE.playTurnNotifications(new String[] {mTtsTestStringArray.get(mTestStringIndex)});
      mTestStringIndex++;
      if (mTestStringIndex >= mTtsTestStringArray.size())
        mTestStringIndex = 0;
      return true;
    });

    TtsPlayer.sOnReloadCallback = () ->
    {
      Toast.makeText(requireContext(), "TTS engine reloaded", Toast.LENGTH_SHORT).show();
      onVoiceReady();
    };

    initVolume();
    initTtsLangInfoLink();
    initSpeedCamerasPrefs();
  }

  private void onTestResult(@NonNull TtsPlayer.TestResult result)
  {
    final View view = getView();
    if (view == null || !isResumed())
      return;
    @StringRes
    final int message = switch (result)
    {
      case DONE -> R.string.in_car_voice_test_done;
      case FAILED -> R.string.in_car_voice_test_failed;
      case TIMEOUT -> R.string.in_car_voice_test_timeout;
      case NO_FOCUS -> R.string.in_car_voice_test_no_focus;
      case BUSY -> R.string.in_car_voice_test_busy;
    };
    Utils.showSnackbar(view, getString(message));
  }

  @Override
  public void onResume()
  {
    super.onResume();
    TtsPlayer.removeStateChangedListener(mVoiceReady);
    if (BuildConfig.IS_IN_CAR)
    {
      final TtsPlayer.State state = TtsPlayer.getState();
      if (state == TtsPlayer.State.UNAVAILABLE || state == TtsPlayer.State.INITIALIZING)
        TtsPlayer.INSTANCE.prepareForNavigation(requireContext());
      if (TtsPlayer.getState() == TtsPlayer.State.INITIALIZING)
        TtsPlayer.addStateChangedListener(mVoiceReady);
    }
    updateTts();
  }

  private void onVoiceReady()
  {
    if (TtsPlayer.getState() == TtsPlayer.State.INITIALIZING)
      return;
    // refreshLanguages itself notifies listeners. Unsubscribe before probing.
    TtsPlayer.removeStateChangedListener(mVoiceReady);
    updateTts();
  }

  @Override
  public void onStop()
  {
    if (BuildConfig.IS_IN_CAR)
      TtsPlayer.INSTANCE.cancelVoiceTest(mTestResult);
    if (mTestPlayer != null)
    {
      mTestPlayer.release();
      mTestPlayer = null;
    }
    super.onStop();
  }

  @Override
  public void onDestroyView()
  {
    TtsPlayer.removeStateChangedListener(mVoiceReady);
    TtsPlayer.sOnReloadCallback = null;
    super.onDestroyView();
  }

  private void onInstallDataResult()
  {
    updateTts();

    LanguageData lang = mLanguages.get(mSelectedLanguage);
    if (lang != null && lang.downloaded)
      setLanguage(lang);
  }

  private void enableListeners(boolean enable)
  {
    mTtsPrefEnabled.setOnPreferenceChangeListener(enable ? mEnabledListener : null);
    mTtsPrefLanguages.setOnPreferenceChangeListener(enable ? mLangListener : null);
    mTtsPrefStreetNames.setOnPreferenceChangeListener(enable ? mStreetNameListener : null);
  }

  private void setLanguage(@NonNull LanguageData lang)
  {
    // A voice download can finish after the driver has muted guidance.
    if (TtsPlayer.INSTANCE.setLanguage(lang) && !BuildConfig.IS_IN_CAR)
      TtsPlayer.setEnabled(true);
    updateTts();
  }

  private void showVoiceControls(boolean enabled)
  {
    updateGoogleTtsInfoSummary(enabled ? R.string.prefs_languages_information
                                       : R.string.prefs_languages_information_off);
    mTtsPrefLanguages.setVisible(enabled || !TtsPlayer.getState().isReady());
    mTtsPrefStreetNames.setVisible(enabled);
    mTtsVolume.setVisible(enabled);
    mTestEnablesVoice = BuildConfig.IS_IN_CAR && !enabled && TtsPlayer.getState() == TtsPlayer.State.READY_OFF;
    mTtsVoiceTest.setTitle(mTestEnablesVoice ? R.string.in_car_navigation_voice_test
                                             : R.string.pref_tts_test_voice_title);
    mTtsVoiceTest.setVisible(enabled || mTestEnablesVoice);
  }

  private void updateTts()
  {
    enableListeners(false);

    final List<LanguageData> languages = BuildConfig.IS_IN_CAR && TtsPlayer.getState() == TtsPlayer.State.INITIALIZING
                                           ? Collections.emptyList()
                                           : TtsPlayer.INSTANCE.refreshLanguages();
    mLanguages.clear();
    mCurrentLanguage = null;
    mTtsTestStringArray = null;

    if (languages.isEmpty())
    {
      mTtsPrefEnabled.setChecked(false);
      mTtsPrefEnabled.setEnabled(false);
      mTtsPrefEnabled.setSummary(R.string.pref_tts_unavailable);
      mTtsPrefStreetNames.setVisible(false);
      mTtsPrefLanguages.setVisible(false);
      mTtsPrefLanguages.setSummary(null);
      mTtsVolume.setVisible(false);
      mTtsVoiceTest.setVisible(false);
      updateGoogleTtsInfoSummary(R.string.prefs_languages_information_off);

      enableListeners(true);
      return;
    }

    mTtsPrefEnabled.setEnabled(true);
    mTtsPrefEnabled.setSummary(null);

    final CharSequence[] entries = new CharSequence[languages.size()];
    final CharSequence[] values = new CharSequence[languages.size()];
    for (int i = 0; i < languages.size(); i++)
    {
      LanguageData lang = languages.get(i);
      entries[i] = lang.name;
      values[i] = lang.internalCode;

      mLanguages.put(lang.internalCode, lang);
    }

    mTtsPrefLanguages.setEntries(entries);
    mTtsPrefLanguages.setEntryValues(values);

    mCurrentLanguage = TtsPlayer.getSelectedLanguage(languages);
    final boolean available = mCurrentLanguage != null && mCurrentLanguage.downloaded && TtsPlayer.getState().isReady();
    mTtsPrefEnabled.setChecked(available && TtsPlayer.isEnabled());
    showVoiceControls(available && TtsPlayer.isEnabled());
    mTtsPrefLanguages.setSummary(available ? mCurrentLanguage.name : null);
    mTtsPrefLanguages.setValue(available ? mCurrentLanguage.internalCode : null);

    if (available)
    {
      // Update array of TTS test strings. Strings are taken from resources using selected TTS language.
      final Configuration config = new Configuration(getResources().getConfiguration());
      config.setLocale(mCurrentLanguage.locale);
      final Resources resources = requireContext().createConfigurationContext(config).getResources();
      if (BuildConfig.IS_IN_CAR)
        mTtsTestStringArray = Collections.singletonList(resources.getString(R.string.pref_tts_enable_title));
      else
      {
        mTtsTestStringArray = Arrays.asList(resources.getStringArray(R.array.app_tips));
        Collections.shuffle(mTtsTestStringArray);
      }
      mTestStringIndex = 0;
    }

    enableListeners(true);
  }

  @SuppressWarnings("ConstantConditions")
  private void initVolume()
  {
    mTtsVolume = getPreference(getString(R.string.pref_tts_volume));
    mTtsVolume.setMin((int) (Config.TTS.Defaults.VOLUME_MIN * 100));
    mTtsVolume.setMax((int) (Config.TTS.Defaults.VOLUME_MAX * 100));
    mTtsVolume.setUpdatesContinuously(true);
    mTtsVolume.setOnPreferenceClickListener(preference -> {
      setTtsVolume(Config.TTS.Defaults.VOLUME);
      return true;
    });
    mTtsVolume.setOnPreferenceChangeListener((preference, newValue) -> {
      setTtsVolume(((float) ((int) newValue)) / 100);
      return true;
    });
    setTtsVolume(TtsPlayer.INSTANCE.getVolume());
  }

  private void setTtsVolume(final float volume)
  {
    final int volumeInt = (int) (volume * 100);
    mTtsVolume.setValue(volumeInt);
    mTtsVolume.setSummary(Integer.toString(volumeInt));
    TtsPlayer.INSTANCE.setVolume(volume);
  }

  private void updateGoogleTtsInfoSummary(@StringRes int textResId)
  {
    final String gpText = "Google Play";
    final String text = getString(textResId);
    final int gpTextStart = text.indexOf(gpText);
    final int gpTextEnd = gpTextStart + gpText.length();
    final Spannable link = new SpannableString(text);
    if (gpTextStart != -1)
    {
      link.setSpan(new ClickableSpan() {
        @Override
        public void onClick(@NonNull View widget)
        {
          // Do nothing. We just want to highlight the text.
        }
      }, gpTextStart, gpTextEnd, 0);
    }
    mTtsLangInfo.setSummary(link);
    mTtsLangInfo.setOnPreferenceClickListener(preference -> {
      Utils.openUrl(requireContext(), requireContext().getString(R.string.google_play_tts_link));
      return false;
    });
  }

  private void initTtsLangInfoLink()
  {
    final Preference ttsLangInfoLink = getPreference(getString(R.string.pref_tts_info_link));
    final String ttsLinkText = getString(R.string.prefs_languages_information_off_link);
    final Spannable link = new SpannableString(ttsLinkText + "↗");
    // Set link color.
    link.setSpan(
        new ForegroundColorSpan(ContextCompat.getColor(
            requireContext(), UiUtils.getStyledResourceId(requireContext(), androidx.appcompat.R.attr.colorAccent))),
        0, ttsLinkText.length(), 0);
    ttsLangInfoLink.setSummary(link);

    final String ttsInfoUrl = requireActivity().getString(R.string.tts_info_link);
    ttsLangInfoLink.setOnPreferenceClickListener(preference -> {
      Utils.openUrl(requireContext(), ttsInfoUrl);
      return false;
    });
  }

  private void initSpeedCamerasPrefs()
  {
    final ListPreference pref = getPreference(getString(R.string.pref_tts_speed_cameras));
    pref.setSummary(pref.getEntry());
    pref.setOnPreferenceChangeListener((preference, newValue) -> {
      final String speedCamModeValue = (String) newValue;
      final SpeedCameraMode newCamMode = SpeedCameraMode.valueOf(speedCamModeValue);
      final CharSequence summary = pref.getEntries()[newCamMode.ordinal()];
      pref.setSummary(summary);
      if (pref.getValue().equals(newValue))
        return true;

      onSpeedCamerasPrefChanged(newCamMode);
      return true;
    });
  }

  private void onSpeedCamerasPrefChanged(@NonNull SpeedCameraMode newCamMode)
  {
    Framework.setSpeedCamerasMode(newCamMode);
  }
}

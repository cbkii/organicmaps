#!/usr/bin/env bash

usage() {
  cat <<'USAGE'
Usage: smoke_test_in_car_apk.sh --apk PATH --package PACKAGE [options]

Options:
  --wait-seconds SECONDS   Time each launched process must remain alive (default: 10)
  --proof-dir PATH         Directory for install, launch and logcat evidence
  --skip-route-entry       Skip the landscape route-plan entry regression smoke
USAGE
}

fail() {
  printf '::error::%s\n' "$*" >&2
  exit 1
}

require_value() {
  local option="$1"
  local value="${2:-}"
  [[ -n "${value}" ]] || fail "${option} requires a value."
}

apk=""
package_name=""
wait_seconds="10"
proof_dir=""
route_entry_smoke="true"
route_entry_result="not-run"
original_accelerometer_rotation=""
original_user_rotation=""
rotation_settings_captured="false"

restore_rotation_settings() {
  if [[ "${rotation_settings_captured}" != "true" ]]; then
    return
  fi

  if [[ "${original_accelerometer_rotation}" == "null" ]]; then
    adb shell settings delete system accelerometer_rotation >/dev/null 2>&1 || true
  else
    adb shell settings put system accelerometer_rotation "${original_accelerometer_rotation}" >/dev/null 2>&1 || true
  fi

  if [[ "${original_user_rotation}" == "null" ]]; then
    adb shell settings delete system user_rotation >/dev/null 2>&1 || true
  else
    adb shell settings put system user_rotation "${original_user_rotation}" >/dev/null 2>&1 || true
  fi
}

trap restore_rotation_settings EXIT

while [[ $# -gt 0 ]]; do
  case "$1" in
    --apk)
      require_value "$1" "${2:-}"
      apk="$2"
      shift 2
      ;;
    --package)
      require_value "$1" "${2:-}"
      package_name="$2"
      shift 2
      ;;
    --wait-seconds)
      require_value "$1" "${2:-}"
      wait_seconds="$2"
      shift 2
      ;;
    --proof-dir)
      require_value "$1" "${2:-}"
      proof_dir="$2"
      shift 2
      ;;
    --skip-route-entry)
      route_entry_smoke="false"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      fail "Unknown argument: $1"
      ;;
  esac
done

[[ -n "${apk}" ]] || fail "--apk is required."
[[ -f "${apk}" ]] || fail "APK not found: ${apk}"
[[ -n "${package_name}" ]] || fail "--package is required."
[[ "${wait_seconds}" =~ ^[1-9][0-9]*$ ]] || fail "--wait-seconds must be a positive integer."
command -v adb >/dev/null 2>&1 || fail "adb was not found."

if [[ -z "${proof_dir}" ]]; then
  base_tmp="${RUNNER_TEMP:-${TMPDIR:-/tmp}}"
  proof_dir="$(mktemp -d "${base_tmp%/}/in-car-launch-smoke.XXXXXX")" ||
    fail "Unable to create a smoke-test proof directory."
fi
mkdir -p "${proof_dir}" || fail "Unable to create proof directory: ${proof_dir}"

adb wait-for-device || fail "No Android test device became available."

installed_path="$(adb shell pm path "${package_name}" 2>/dev/null | tr -d '\r')"
if [[ -n "${installed_path}" ]]; then
  adb uninstall "${package_name}" > "${proof_dir}/uninstall.log" 2>&1 ||
    fail "Unable to remove the previously installed ${package_name}."
fi

if ! adb install --no-streaming "${apk}" > "${proof_dir}/install.log" 2>&1; then
  sed -n '1,200p' "${proof_dir}/install.log" >&2
  fail "Unable to install the InCar APK."
fi

# Organic Maps requests location immediately on a clean install. Pre-grant it so an Android permission-controller
# Activity cannot survive the app force-stop between launch attempts and turn the relaunch check into a UI-dialog test.
# Application.onCreate() still runs from a clean data state, which is the lifecycle boundary this smoke test targets.
permission_log="${proof_dir}/permissions.log"
: > "${permission_log}" || fail "Unable to create permission evidence log."
for permission in android.permission.ACCESS_COARSE_LOCATION android.permission.ACCESS_FINE_LOCATION; do
  if ! adb shell pm grant "${package_name}" "${permission}" >> "${permission_log}" 2>&1; then
    sed -n '1,200p' "${permission_log}" >&2
    fail "Unable to grant ${permission} before launch smoke."
  fi
done

component="$(
  adb shell cmd package resolve-activity --brief \
    -a android.intent.action.MAIN \
    -c android.intent.category.LAUNCHER \
    "${package_name}" 2>/dev/null \
    | tr -d '\r' \
    | tail -n1
)"
[[ "${component}" == "${package_name}/"* ]] ||
  fail "Unable to resolve the launcher activity for ${package_name}: ${component:-not found}"

has_crash_evidence() {
  local app_logcat_file="$1"
  local system_logcat_file="$2"

  grep -E \
      'FATAL EXCEPTION|Fatal signal [0-9]+ \((SIGABRT|SIGSEGV|SIGBUS)\)|Abort message:' \
      "${app_logcat_file}" >/dev/null ||
    grep -E 'tombstoned.*received crash request' "${system_logcat_file}" >/dev/null
}

capture_rotation_settings() {
  local capture_log="${proof_dir}/rotation-settings-capture.txt"
  : > "${capture_log}" || fail "Unable to create rotation-settings evidence log."

  if ! original_accelerometer_rotation="$(adb shell settings get system accelerometer_rotation 2>> "${capture_log}")"; then
    fail "Unable to read accelerometer_rotation before changing emulator rotation."
  fi
  if ! original_user_rotation="$(adb shell settings get system user_rotation 2>> "${capture_log}")"; then
    fail "Unable to read user_rotation before changing emulator rotation."
  fi

  original_accelerometer_rotation="$(printf '%s' "${original_accelerometer_rotation}" | tr -d '\r[:space:]')"
  original_user_rotation="$(printf '%s' "${original_user_rotation}" | tr -d '\r[:space:]')"
  [[ -n "${original_accelerometer_rotation}" ]] ||
    fail "accelerometer_rotation returned an empty value; refusing to mutate rotation settings."
  [[ -n "${original_user_rotation}" ]] ||
    fail "user_rotation returned an empty value; refusing to mutate rotation settings."

  {
    printf 'accelerometer_rotation=%s\n' "${original_accelerometer_rotation}"
    printf 'user_rotation=%s\n' "${original_user_rotation}"
  } >> "${capture_log}"
  rotation_settings_captured="true"
}

wait_for_landscape() {
  local evidence_file="$1"
  local attempt=1
  local window_dump
  local activity_dump
  local current_size
  local width
  local height

  : > "${evidence_file}" || return 1
  while [[ "${attempt}" -le 10 ]]; do
    if window_dump="$(adb shell dumpsys window displays 2>/dev/null | tr -d '\r')"; then
      printf '%s\n' "${window_dump}" > "${evidence_file}"
      current_size="$(printf '%s\n' "${window_dump}" | sed -n 's/.*cur=\([0-9][0-9]*\)x\([0-9][0-9]*\).*/\1 \2/p' | head -n1)"
      if [[ -n "${current_size}" ]]; then
        read -r width height <<< "${current_size}"
        if [[ "${width}" -gt "${height}" ]]; then
          return 0
        fi
      fi
    fi

    if activity_dump="$(adb shell dumpsys activity activities 2>/dev/null | tr -d '\r')"; then
      printf '\n===== activity fallback =====\n%s\n' "${activity_dump}" >> "${evidence_file}"
      if printf '%s\n' "${activity_dump}" | grep -Eq 'Configuration=.*[[:space:]]land([[:space:]}]|$)'; then
        return 0
      fi
    fi

    sleep 1
    attempt=$((attempt + 1))
  done
  return 1
}

launch_once() {
  local attempt="$1"
  local launch_log="${proof_dir}/launch-${attempt}.txt"
  local app_logcat_file="${proof_dir}/logcat-app-${attempt}.txt"
  local system_logcat_file="${proof_dir}/logcat-system-${attempt}.txt"
  local pid

  adb shell am force-stop "${package_name}" ||
    fail "Unable to force-stop ${package_name} before launch ${attempt}."
  adb logcat -c || fail "Unable to clear logcat before launch ${attempt}."

  if ! adb shell am start -W -n "${component}" > "${launch_log}" 2>&1; then
    sed -n '1,200p' "${launch_log}" >&2
    adb logcat -d -v threadtime > "${system_logcat_file}" 2>&1 || true
    fail "am start failed for launch ${attempt}."
  fi

  if grep -Eq '^Error:|^Error type [0-9]+|^Exception' "${launch_log}" ||
     ! grep -Eq '^Status:[[:space:]]+ok$' "${launch_log}"; then
    sed -n '1,200p' "${launch_log}" >&2
    adb logcat -d -v threadtime > "${system_logcat_file}" 2>&1 || true
    fail "am start did not report a successful launch for attempt ${attempt}."
  fi

  sleep "${wait_seconds}"
  pid="$(adb shell pidof -s "${package_name}" 2>/dev/null | tr -d '\r[:space:]')"
  if [[ -z "${pid}" ]]; then
    adb logcat -d -v threadtime > "${system_logcat_file}" 2>&1 || true
    sed -n '1,200p' "${launch_log}" >&2
    tail -n 300 "${system_logcat_file}" >&2
    fail "${package_name} did not remain alive after launch ${attempt}."
  fi

  adb logcat -d -v threadtime > "${system_logcat_file}" 2>&1 ||
    fail "Unable to capture system logcat after launch ${attempt}."
  if ! adb logcat -d -v threadtime --pid="${pid}" > "${app_logcat_file}" 2>&1; then
    cp "${system_logcat_file}" "${app_logcat_file}" ||
      fail "Unable to preserve fallback logcat after launch ${attempt}."
  fi

  if has_crash_evidence "${app_logcat_file}" "${system_logcat_file}"; then
    tail -n 300 "${system_logcat_file}" >&2
    fail "Crash evidence was found after launch ${attempt}."
  fi

  printf 'Launch %s remained alive as pid %s for %s seconds.\n' "${attempt}" "${pid}" "${wait_seconds}"
}

route_entry_once() {
  local route_uri='om://route?sll=-35.2809,149.1300&saddr=Start&dll=-35.2819,149.1320&daddr=Destination&type=vehicle'
  local route_launch_log="${proof_dir}/route-entry-launch.txt"
  local app_logcat_file="${proof_dir}/logcat-app-route-entry.txt"
  local system_logcat_file="${proof_dir}/logcat-system-route-entry.txt"
  local window_log="${proof_dir}/route-entry-window.txt"
  local orientation_log="${proof_dir}/route-entry-orientation.txt"
  local before_pid
  local after_pid

  before_pid="$(adb shell pidof -s "${package_name}" 2>/dev/null | tr -d '\r[:space:]')"
  [[ -n "${before_pid}" ]] || fail "${package_name} was not alive before route-entry smoke."

  capture_rotation_settings
  adb shell settings put system accelerometer_rotation 0 ||
    fail "Unable to disable emulator auto-rotation for landscape route-entry smoke."
  adb shell settings put system user_rotation 1 ||
    fail "Unable to request landscape rotation for route-entry smoke."
  if ! wait_for_landscape "${orientation_log}"; then
    sed -n '1,240p' "${orientation_log}" >&2
    fail "Emulator did not enter landscape before route-entry smoke."
  fi

  adb logcat -c || fail "Unable to clear logcat before route-entry smoke."
  if ! adb shell "am start -W -a android.intent.action.VIEW -c android.intent.category.BROWSABLE -d '${route_uri}' -p '${package_name}'" \
      > "${route_launch_log}" 2>&1; then
    sed -n '1,200p' "${route_launch_log}" >&2
    adb logcat -d -v threadtime > "${system_logcat_file}" 2>&1 || true
    fail "Unable to start the InCar route deep link."
  fi

  if grep -Eq '^Error:|^Error type [0-9]+|^Exception' "${route_launch_log}" ||
     ! grep -Eq '^Status:[[:space:]]+ok$' "${route_launch_log}"; then
    sed -n '1,200p' "${route_launch_log}" >&2
    adb logcat -d -v threadtime > "${system_logcat_file}" 2>&1 || true
    fail "Route-entry deep link did not report a successful launch."
  fi

  sleep "${wait_seconds}"
  after_pid="$(adb shell pidof -s "${package_name}" 2>/dev/null | tr -d '\r[:space:]')"
  adb logcat -d -v threadtime > "${system_logcat_file}" 2>&1 ||
    fail "Unable to capture system logcat after route-entry smoke."
  if [[ -n "${after_pid}" ]] && ! adb logcat -d -v threadtime --pid="${after_pid}" > "${app_logcat_file}" 2>&1; then
    cp "${system_logcat_file}" "${app_logcat_file}" ||
      fail "Unable to preserve fallback route-entry logcat."
  elif [[ -z "${after_pid}" ]]; then
    cp "${system_logcat_file}" "${app_logcat_file}" || true
  fi
  adb shell dumpsys window windows > "${window_log}" 2>&1 || true

  if [[ -z "${after_pid}" ]]; then
    tail -n 300 "${system_logcat_file}" >&2
    fail "${package_name} died during landscape route entry."
  fi
  if [[ "${after_pid}" != "${before_pid}" ]]; then
    tail -n 300 "${system_logcat_file}" >&2
    fail "${package_name} changed pid during landscape route entry (${before_pid} -> ${after_pid})."
  fi
  if has_crash_evidence "${app_logcat_file}" "${system_logcat_file}"; then
    tail -n 300 "${system_logcat_file}" >&2
    fail "Crash evidence was found during landscape route entry."
  fi
  if [[ "${IN_CAR_CI_WORLDS:-0}" == 1 ]]; then
    python3 android/tools/ci_world_maps.py "${package_name}" "${proof_dir}" route-entry "${after_pid}" ||
      fail "Prepared route entry must resume the same map task and submit exactly one plan."
    route_entry_result="passed"
    return
  fi
  if grep -E 'RoutingController.*prepare \(p2p\)|InCarRouting.*Route plan submitted' "${app_logcat_file}" >/dev/null; then
    route_entry_result="passed"
    printf 'Landscape route entry reached RoutingController and remained alive as pid %s for %s seconds.\n' \
      "${after_pid}" "${wait_seconds}"
    return
  fi

  # A clean CI install deliberately has no World/WorldCoasts map data. In that state Organic Maps routes the
  # deep link through DownloadResourcesLegacyActivity before MwmActivity/routing can be entered. This is not a
  # route regression: keep the process/crash assertions above, record the limitation explicitly, and rely on the
  # qualifier-wide routing layout contract check until a prepared-map emulator or physical TS18 exercises the path.
  if grep -E "${package_name}/app\.organicmaps\.DownloadResourcesLegacyActivity|app\.organicmaps\.DownloadResourcesLegacyActivity" \
      "${window_log}" "${system_logcat_file}" >/dev/null; then
    route_entry_result="blocked-by-resource-bootstrap"
    printf 'Landscape route-entry runtime check blocked by clean-install resource bootstrap; process remained alive as pid %s.\n' \
      "${after_pid}"
    return
  fi

  tail -n 300 "${system_logcat_file}" >&2
  fail "Landscape route-entry deep link did not reach RoutingController.prepare(p2p)."
}

launch_once 1
launch_once 2
if [[ "${IN_CAR_CI_WORLDS:-0}" == 1 ]]; then
  # Retain both clean launches before exercising the offline map path on the AVD.
  python3 android/tools/ci_world_maps.py "${package_name}" "${proof_dir}" seed "${apk}" \
    "${IN_CAR_CI_WORLD_APK:?missing offline profileable APK}" >"${proof_dir}/fixtures.txt" ||
    fail "Could not verify the emulator's World fixtures."
  launch_once prepared
  python3 android/tools/ci_world_maps.py "${package_name}" "${proof_dir}" prepared ||
    fail "Prepared launch did not reach the map."
fi
if [[ "${route_entry_smoke}" == "true" ]]; then
  route_entry_once
  if [[ "${IN_CAR_CI_WORLDS:-0}" == 1 && "${route_entry_result}" != passed ]]; then
    fail "The prepared emulator did not reach route planning."
  fi
else
  route_entry_result="skipped"
fi
adb shell am force-stop "${package_name}" ||
  fail "Unable to force-stop ${package_name} after the smoke test."

if [[ -n "${GITHUB_STEP_SUMMARY:-}" ]]; then
  {
    echo '### In-car APK launch smoke'
    echo
    printf -- '- Package: `%s`\n' "${package_name}"
    printf -- '- Launcher: `%s`\n' "${component}"
    echo '- Clean app-data state with location pre-granted for deterministic relaunch: `yes`'
    echo '- Clean cold launches: `2`'
    if [[ "${IN_CAR_CI_WORLDS:-0}" == 1 ]]; then
      echo '- Additional offline launch: `MwmActivity resumed`'
    fi
    printf -- '- Alive window per launch: `%s seconds`\n' "${wait_seconds}"
    case "${route_entry_result}" in
      passed)
        echo '- Landscape route-entry deep link: `reached RoutingController and passed without process replacement`'
        ;;
      blocked-by-resource-bootstrap)
        echo '- Landscape route-entry deep link: `runtime path blocked by clean-install resource bootstrap; process/crash checks passed`'
        ;;
      *)
        echo '- Landscape route-entry deep link: `skipped`'
        ;;
    esac
    echo '- Fatal Java/native crash and tombstone scan: `passed`'
  } >> "${GITHUB_STEP_SUMMARY}"
fi

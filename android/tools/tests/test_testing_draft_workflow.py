import subprocess
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
DRAFT = (ROOT / ".github/workflows/testing-apk-draft.yml").read_text(encoding="utf-8")
PUBLISH = (ROOT / ".github/workflows/testing-apk-publish.yml").read_text(encoding="utf-8")
HELPER = (ROOT / "scripts/ci/build-incar-testing-input.sh").read_text(encoding="utf-8")


class TestingDraftWorkflowTests(unittest.TestCase):
    def test_latest_code_and_trusted_checkouts(self):
        script = ROOT / "scripts/ci/testing_version.py"
        cmd = [sys.executable, "-I", str(script)]
        self.assertEqual(subprocess.check_output(cmd + ["in-car-v2.3.1"], text=True).strip(), "1002003001")
        for invalid in ("", "v1.0", "in-car-v2.3.1-rc1", "in-car-v2.3.1\nBAD=1", "v2100.0.0"):
            self.assertNotEqual(subprocess.run(cmd + [invalid], capture_output=True).returncode, 0)
        for workflow in (DRAFT, PUBLISH):
            self.assertIn("releases/latest", workflow)
        self.assertLess(DRAFT.index("orchestrator/scripts/ci/testing_version.py"), DRAFT.index("Checkout requested source"))
        self.assertIn("publisher-tools/scripts/ci/testing_version.py", PUBLISH)
        self.assertIn("versionCode='$TS18_TESTING_VERSION_CODE'", PUBLISH)

    def test_fixed_draft_title_and_stable_version_code(self):
        self.assertIn("TEST_RELEASE_TITLE: 000 Testing Only Version", PUBLISH)
        self.assertIn("TEST_RELEASE_TAG: 000-testing-only", PUBLISH)
        self.assertIn("is_expected_draft_tag", PUBLISH)
        self.assertIn("^untagged-[0-9a-f]+$", PUBLISH)
        self.assertIn("requested tag remains", PUBLISH)
        self.assertIn('version_name="0.0.0-InCar"', HELPER)
        self.assertIn('version_code="${TS18_TESTING_VERSION_CODE:?Latest stable version code required}"', HELPER)
        self.assertIn('testing_package "app.organicmaps.incar"', HELPER)
        self.assertIn('testing_abi "arm64-v8a"', HELPER)

    def test_refresh_is_explicit_not_every_successful_android_check(self):
        self.assertNotIn("workflow_run:", DRAFT)
        self.assertIn("pull_request_target:", DRAFT)
        self.assertIn("issue_comment:", DRAFT)
        self.assertNotIn("pull_request_review_comment:", DRAFT)
        self.assertIn("opened", DRAFT)
        self.assertIn("labeled", DRAFT)
        self.assertIn("synchronize", DRAFT)
        self.assertIn("/testing-apk", DRAFT)
        self.assertIn("testing-apk", DRAFT)

    def test_manual_source_is_distinct_from_workflow_ref(self):
        self.assertIn("source_to_build:", DRAFT)
        self.assertIn("Use workflow from", DRAFT)
        self.assertIn("GITHUB_REF_NAME", DRAFT)
        self.assertIn("DEFAULT_BRANCH", DRAFT)
        self.assertIn("PR #$pr_number was not found", DRAFT)
        self.assertIn("could not be resolved", DRAFT)

    def test_marker_requests_apply_visible_testing_label_without_recursive_build(self):
        self.assertIn("ensure_testing_label", DRAFT)
        self.assertIn("commit-command", DRAFT)
        self.assertIn("pr-comment-command", DRAFT)
        self.assertIn("OWNER|MEMBER|COLLABORATOR", DRAFT)
        self.assertIn("EVENT_IS_PR_ISSUE", DRAFT)
        self.assertIn("TRIGGER_ACTOR", DRAFT)
        self.assertIn("github-actions[bot]", DRAFT)

    def test_requested_source_build_is_read_only_and_handoff_is_seven_days(self):
        self.assertIn("retention-days: 7", DRAFT)
        self.assertIn("permissions:\n      contents: read", DRAFT)
        self.assertIn("Checkout trusted build helper", DRAFT)
        self.assertIn("Checkout requested source", DRAFT)
        self.assertIn("persist-credentials: false", DRAFT)

    def test_shared_helper_owns_incar_testing_build(self):
        self.assertIn("build-incar-testing-input.sh", DRAFT)
        self.assertIn("verify_android_repo_scope.py", HELPER)
        self.assertIn("app:testInCarDebug assembleInCarDebug", HELPER)
        self.assertIn(":app:assembleInCarRelease", HELPER)
        self.assertIn("--configure-on-demand", HELPER)
        self.assertIn('-PinCarReleaseVersionName="$base_version_name"', HELPER)
        self.assertIn('-PinCarReleaseVersionCode="$version_code"', HELPER)

    def test_publisher_uses_explicit_signing_secrets_and_release_environment(self):
        self.assertNotIn("secrets: inherit", DRAFT)
        self.assertIn("environment: release", PUBLISH)
        for name in ("KEYSTORE_BASE64", "KEYSTORE_PASSWORD", "KEY_ALIAS", "KEY_PASSWORD"):
            self.assertIn(name, DRAFT)
            self.assertIn(name, PUBLISH)

    def test_publisher_adopts_github_internal_untagged_draft_identity(self):
        self.assertIn("The managed marker + fixed title are the durable draft identity.", PUBLISH)
        self.assertIn('contains(\\"$MANAGED_MARKER\\")', PUBLISH)
        self.assertIn("is_expected_draft_tag \"$release_tag\"", PUBLISH)
        self.assertIn("tag_name", (ROOT / "scripts/ci/reconcile_testing_release.py").read_text(encoding="utf-8"))
        self.assertIn("untagged-[0-9a-f]+", (ROOT / "scripts/ci/reconcile_testing_release.py").read_text(encoding="utf-8"))
        self.assertIn(
            "actions/download-artifact@634f93cb2916e3fdff6788551b99b062d0335ce0 # v5",
            PUBLISH,
        )

    def test_missing_or_duplicated_handoff_is_failure(self):
        self.assertIn("Expected exactly one unexpired", PUBLISH)
        self.assertNotIn("nothing to refresh", PUBLISH)
        self.assertIn("build_run_id", PUBLISH)
        self.assertIn("does not match source artifact run", PUBLISH)
        self.assertIn("incar-debug.apk", PUBLISH)
        self.assertIn("incar-release.apk", PUBLISH)

    def test_install_apk_is_re_signed_and_verified_as_incar(self):
        self.assertIn("organicmaps-incar-testing.jks", PUBLISH)
        self.assertIn("app.organicmaps.incar", PUBLISH)
        self.assertIn("versionCode='$TS18_TESTING_VERSION_CODE'", PUBLISH)
        self.assertIn("versionName='0.0.0-InCar'", PUBLISH)
        self.assertIn("lib/arm64-v8a/liborganicmaps.so", PUBLISH)

    def test_only_real_publication_is_serialized(self):
        self.assertNotIn("concurrency:\n  group: testing-only-draft-release", DRAFT)
        self.assertIn("group: testing-only-draft-release-${{ github.repository }}", PUBLISH)
        self.assertIn("cancel-in-progress: false", PUBLISH)

    def test_publisher_retains_two_identified_complete_snapshot_groups(self):
        self.assertIn('group_id="PR${pr_number}-${source_sha:0:7}"', PUBLISH)
        self.assertIn('group_id="SHA-${built_sha:0:7}"', PUBLISH)
        self.assertIn('for entry in "${groups[@]:2}"', PUBLISH)
        self.assertIn("newest two complete snapshot groups are retained", PUBLISH)
        self.assertIn("BUILD_INFO.txt", PUBLISH)
        self.assertIn("group_complete", PUBLISH)
        self.assertIn("Removing incomplete TESTING asset group", PUBLISH)
        self.assertIn("Removing incomplete legacy TESTING asset group", PUBLISH)

    def test_metadata_is_uploaded_last_as_group_commit_marker(self):
        install = PUBLISH.index('upload_asset "$release_id" "outgoing/$INSTALL_NAME"')
        debug = PUBLISH.index('upload_asset "$release_id" "outgoing/$DEBUG_NAME"')
        signer = PUBLISH.index('upload_asset "$release_id" "outgoing/$SIGNER_NAME"')
        sums = PUBLISH.index('upload_asset "$release_id" "outgoing/$SUMS_NAME"')
        info = PUBLISH.index('upload_asset "$release_id" "outgoing/$INFO_NAME"')
        self.assertLess(install, info)
        self.assertLess(debug, info)
        self.assertLess(signer, info)
        self.assertLess(sums, info)

    def test_release_notes_are_reconciled_from_txt_and_verified(self):
        reconciler = (ROOT / "scripts/ci/reconcile_testing_release.py").read_text(encoding="utf-8")
        repair = (ROOT / ".github/workflows/testing-apk-reconcile-notes.yml").read_text(encoding="utf-8")
        self.assertIn("reconcile_testing_release.py", PUBLISH)
        self.assertIn("Checkout trusted release-note reconciler", PUBLISH)
        self.assertIn("notes_schema_version=2", PUBLISH)
        self.assertIn("change_%d=%s", PUBLISH)
        self.assertNotIn('body="$RUNNER_TEMP/testing-release-body.md"', PUBLISH)
        self.assertIn("## Current TESTING builds", reconciler)
        self.assertIn("<!-- testing-apk-draft-managed -->", reconciler)
        self.assertIn("<!-- testing-apk-notes:begin -->", reconciler)
        self.assertIn("<!-- testing-apk-notes:end -->", reconciler)
        self.assertIn("BUILD_INFO checksum mismatch", reconciler)
        self.assertIn("Release PATCH/read-back mismatch", reconciler)
        self.assertIn("workflow_dispatch:", repair)
        self.assertIn("testing-only-draft-release-${{ github.repository }}", repair)
        self.assertIn("reconcile_testing_release.py", repair)


    def test_changed_testing_ci_jobs_pin_ubuntu_24_04(self):
        self.assertNotIn("ubuntu-latest", DRAFT)
        self.assertNotIn("ubuntu-latest", PUBLISH)
        self.assertIn("ubuntu-24.04", DRAFT)
        self.assertIn("ubuntu-24.04", PUBLISH)


if __name__ == "__main__":
    unittest.main()

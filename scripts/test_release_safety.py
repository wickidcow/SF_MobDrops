"""Regression protection for MobDrops CI: existing releases are immutable."""
import re
import unittest
from pathlib import Path

WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "build.yml"


def audit_readonly_build(text: str) -> None:
    """Keep regular push/PR/dispatch builds read-only and retain raw JARs."""
    if not re.search(r"(?m)^permissions:\s*\n  contents: read\s*$", text):
        raise ValueError("CI must grant read-only repository contents")
    if re.search(r"(?im)^\s*contents:\s*write\b", text):
        raise ValueError("CI must never grant release-writing credentials")
    if re.search(r"(?i)\bgh\s+release\s+(?:upload|create|delete|edit)\b|--clobber", text):
        raise ValueError("An ordinary build may not create or mutate release assets")
    if re.search(r"(?im)^\s*-\s*name:\s*publish\b", text):
        raise ValueError("The shared build must not contain a publishing step")
    if not re.search(r"(?m)^\s*-\s*name:\s*Upload raw JAR artifact\s*$", text):
        raise ValueError("Raw JAR artifact upload must remain available")
    for required in (
        "archive: false",
        "if-no-files-found: error",
        'SOURCE="target/${OUTPUT_NAME}"',
        'JAR="dist/${OUTPUT_NAME}"',
        'java-version: \'25\'',
        "Run MobDrops unit tests with MockBukkit 26.2",
        "Compile against Slimefun Legacy / Paper 1.21.11",
        "Compile against Slimefun Legacy / Paper 26.2",
        "Compile against Slimefun Legacy / Paper 26.3 stable",
    ):
        if required not in text:
            raise ValueError(f"Required build and JAR evidence removed: {required}")


class ReleaseSafetyTest(unittest.TestCase):
    def test_real_build_workflow_cannot_publish_existing_versions(self):
        audit_readonly_build(WORKFLOW.read_text(encoding="utf-8"))

    def test_fails_closed_if_release_writes_or_clobber_return(self):
        original = WORKFLOW.read_text(encoding="utf-8")
        for token in (
            "contents: write",
            "gh release upload v1.0.4 candidate.jar",
            "gh release create v1.0.4 candidate.jar",
            "--clobber",
            "- name: Publish raw JAR release asset",
        ):
            with self.subTest(token=token):
                with self.assertRaises(ValueError):
                    audit_readonly_build(original + "\n" + token + "\n")

    def test_fails_closed_if_raw_jar_artifact_or_read_only_token_disappears(self):
        original = WORKFLOW.read_text(encoding="utf-8")
        for candidate in (
            original.replace("contents: read", "contents: write"),
            original.replace("archive: false", "archive: true"),
            original.replace("Upload raw JAR artifact", "Upload only source archive"),
        ):
            with self.subTest(candidate=candidate[-80:]):
                with self.assertRaises(ValueError):
                    audit_readonly_build(candidate)


ROOT = WORKFLOW.parents[2]

class ExplicitPublisherTest(unittest.TestCase):
    def test_separate_explicit_publisher_retains_read_only_build(self):
        w = (ROOT / ".github/workflows/publish-release.yml").read_text(encoding="utf-8")
        for required in ("workflow_dispatch:", "inputs.publish == true", "refs/heads/main", "expected_source_sha", "build_run_id", "skip-decompress: true", "verify_release_candidate.py receipt", "verify_release_candidate.py jar", "--verify-tag", "HTTP 404", 'cmp "dist/$OUTPUT_NAME"'):
            self.assertIn(required, w)
        self.assertNotIn("--clobber", w)
        for required in ("workflow_run:", "github.event.workflow_run.event == 'push'", "github.event.workflow_run.head_branch == 'main'", "github.event.workflow_run.conclusion == 'success'", "github.event.workflow_run.head_repository.full_name == github.repository", "contains(github.event.workflow_run.head_commit.message, '[release-mobdrops-1.0.5]')", "git log -1 --format=%B | grep -Fq '[release-mobdrops-1.0.5]'", "github.event.workflow_run.head_sha || inputs.expected_source_sha", "github.event.workflow_run.id || inputs.build_run_id"):
            self.assertIn(required, w)

    def test_receipt_and_jar_reject_wrong_source_and_digest(self):
        import hashlib
        import sys
        import tempfile
        import zipfile
        sys.path.insert(0, str(ROOT / "scripts"))
        from verify_release_candidate import receipt, verify_jar
        source = "a" * 40
        repo = "wickidcow/SF_MobDrops"
        name = "SF_MobDrops1.0.5.jar"
        run = dict(id=1, path=".github/workflows/build.yml", event="push", head_branch="main", head_sha=source, status="completed", conclusion="success", head_repository={"full_name": repo})
        a = dict(id=2, name=name, expired=False, digest="sha256:"+"b"*64, size_in_bytes=42, workflow_run={"head_sha":source,"id":1,"head_branch":"main"})
        self.assertEqual(receipt(run, {"artifacts":[a]}, repo, source, "1", name), (2, "b"*64, 42))
        for bad in ({"event":"pull_request"}, {"head_sha":"c"*40}, {"conclusion":"failure"}, {"path":".github/workflows/other.yml"}):
            with self.assertRaises(ValueError):
                receipt({**run, **bad}, {"artifacts":[a]}, repo, source, "1", name)
        with self.assertRaises(ValueError):
            receipt(run, {"artifacts":[a,a]}, repo, source, "1", name)
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / name
            with zipfile.ZipFile(p, "w") as z:
                z.writestr("plugin.yml", "name: SFMobDrops\nversion: '1.0.5'\n")
                z.writestr("dev/walshy/sfmobdrops/SfMobDrops.class", bytes.fromhex("cafebabe00000041"))
            data = p.read_bytes()
            digest = hashlib.sha256(data).hexdigest()
            verify_jar(p, digest, len(data), "1.0.5")
            for args in (("0"*64, len(data), "1.0.5"), (digest, len(data)+1, "1.0.5"), (digest, len(data), "1.0.4")):
                with self.assertRaises(ValueError):
                    verify_jar(p, *args)



if __name__ == "__main__":
    unittest.main()

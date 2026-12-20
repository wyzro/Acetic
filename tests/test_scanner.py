import tempfile
import unittest
from pathlib import Path

from acetic.cleaner import clean_targets
from acetic.scanner import scan_roots, validate_clean_target


class AceticTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.project = self.root / "demo"
        (self.project / "target" / "debug").mkdir(parents=True)
        (self.project / "src").mkdir()
        (self.project / "Cargo.toml").write_text(
            '[package]\nname = "demo"\nversion = "1.2.3"\nedition = "2021"\n')
        (self.project / "Cargo.lock").write_text("")
        (self.project / "src" / "main.rs").write_text("fn main() {}")
        (self.project / "target" / "debug" / "demo").write_bytes(b"x" * 4096)
        # A crate inside target must never be reported as a project.
        fake = self.project / "target" / "debug" / "fake"
        fake.mkdir()
        (fake / "Cargo.toml").write_text('[package]\nname = "fake"\n')

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_scan_finds_project_and_sizes_target(self) -> None:
        result = scan_roots([self.root])
        self.assertEqual(len(result.projects), 1)
        project = result.projects[0]
        self.assertEqual(project.name, "demo")
        self.assertGreaterEqual(project.target_bytes, 4096)
        self.assertEqual(project.breakdown[0].name, "debug")
        self.assertTrue(project.cleanable)

    def test_workspace_kind_and_members(self) -> None:
        (self.project / "Cargo.toml").write_text(
            '[workspace]\nmembers = ["a", "b"]\n')
        project = scan_roots([self.root]).projects[0]
        self.assertEqual(project.kind, "workspace")
        self.assertEqual(project.member_count, 2)

    def test_clean_removes_only_target(self) -> None:
        results = clean_targets(
            [(self.project, self.project / "target")], mode="permanent")
        self.assertTrue(results[0].ok)
        self.assertFalse((self.project / "target").exists())
        self.assertTrue((self.project / "src" / "main.rs").exists())

    def test_gate_refuses_non_target_directory(self) -> None:
        checks = validate_clean_target(self.project, self.project / "src")
        self.assertFalse(all(c.ok for c in checks))
        results = clean_targets(
            [(self.project, self.project / "src")], mode="permanent")
        self.assertFalse(results[0].ok)
        self.assertTrue((self.project / "src" / "main.rs").exists())

    def test_gate_refuses_while_build_lock_exists(self) -> None:
        (self.project / "target" / ".cargo-lock").write_text("")
        results = clean_targets(
            [(self.project, self.project / "target")], mode="permanent")
        self.assertFalse(results[0].ok)
        self.assertTrue((self.project / "target").exists())


if __name__ == "__main__":
    unittest.main()

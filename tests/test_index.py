import os
import tempfile
import unittest
from pathlib import Path

from acetic.index_cache import TargetCache
from acetic.scanner import measure_target, scan_roots


class IndexCacheTest(unittest.TestCase):
    def test_second_measure_uses_cache(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "target"
            (target / "debug").mkdir(parents=True)
            (target / "debug" / "app").write_bytes(b"x" * 2048)
            # Pin mtimes: NTFS updates directory timestamps lazily, which
            # would change the signature between the two measures.
            stamp = 1_700_000_000
            for path in (target / "debug" / "app", target / "debug", target):
                os.utime(path, (stamp, stamp))
            cache = TargetCache(root / "index.json")
            first = measure_target(target, cache)
            cache.save()
            self.assertFalse(first[4])
            reloaded = TargetCache(root / "index.json")
            second = measure_target(target, reloaded)
            self.assertTrue(second[4])
            self.assertEqual(first[0], second[0])
            self.assertEqual(reloaded.hits, 1)

    def test_orphan_target_is_reported_not_cleanable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            orphan = root / "old-project" / "target"
            (orphan / "debug" / ".fingerprint").mkdir(parents=True)
            (orphan / "CACHEDIR.TAG").write_text("Signature: 8a477f597d28d172789f06886806bc55")
            (orphan / "debug" / "app").write_bytes(b"x" * 1024)
            result = scan_roots([root], use_cache=False)
            self.assertEqual(len(result.projects), 1)
            project = result.projects[0]
            self.assertEqual(project.kind, "orphan-target")
            self.assertFalse(project.cleanable)
            self.assertGreater(project.target_bytes, 0)


if __name__ == "__main__":
    unittest.main()

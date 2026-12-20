import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from acetic.trash import move_to_trash


@unittest.skipUnless(sys.platform.startswith("linux"), "freedesktop trash")
class TrashTest(unittest.TestCase):
    def test_move_to_trash_writes_info_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "target"
            target.mkdir()
            (target / "artifact").write_text("x")
            with mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(root / "data")}):
                self.assertTrue(move_to_trash(target))
            self.assertFalse(target.exists())
            trashed = root / "data" / "Trash" / "files" / "target"
            self.assertTrue((trashed / "artifact").exists())
            info = root / "data" / "Trash" / "info" / "target.trashinfo"
            self.assertIn("Path=", info.read_text())


if __name__ == "__main__":
    unittest.main()

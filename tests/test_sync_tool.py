import os
import tempfile
import time
import unittest
from pathlib import Path

from sync_tool import DEFAULT_EXCLUDES, SyncConfig, sync_once


def make_config(source: Path, destination: Path, **overrides) -> SyncConfig:
    data = {
        "source": source,
        "destination": destination,
        "delete": False,
        "dry_run": False,
        "checksum": False,
        "excludes": tuple(DEFAULT_EXCLUDES),
        "retries": 1,
        "retry_delay": 0.01,
        "interval": None,
        "stable_seconds": 0.0,
    }
    data.update(overrides)
    return SyncConfig(**data)


class SyncToolTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.base = Path(self.temp_dir.name)
        self.source = self.base / "source"
        self.destination = self.base / "destination"
        self.source.mkdir()

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def write_source(self, relative_path: str, content: str) -> Path:
        path = self.source / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def test_copies_new_files(self) -> None:
        self.write_source("nested/output.xml", "hello")

        stats = sync_once(make_config(self.source, self.destination), logger=lambda _message: None)

        self.assertEqual(stats.copied, 1)
        self.assertEqual((self.destination / "nested/output.xml").read_text(encoding="utf-8"), "hello")

    def test_updates_changed_files(self) -> None:
        self.write_source("output.xml", "v1")
        sync_once(make_config(self.source, self.destination), logger=lambda _message: None)

        time.sleep(2.1)
        self.write_source("output.xml", "v2")
        stats = sync_once(make_config(self.source, self.destination), logger=lambda _message: None)

        self.assertEqual(stats.copied, 1)
        self.assertEqual((self.destination / "output.xml").read_text(encoding="utf-8"), "v2")

    def test_excludes_patterns(self) -> None:
        self.write_source("output.xml", "keep")
        self.write_source("debug.tmp", "skip")

        config = make_config(self.source, self.destination, excludes=tuple(DEFAULT_EXCLUDES) + ("*.tmp",))
        stats = sync_once(config, logger=lambda _message: None)

        self.assertEqual(stats.copied, 1)
        self.assertTrue((self.destination / "output.xml").exists())
        self.assertFalse((self.destination / "debug.tmp").exists())

    def test_delete_removes_destination_entries_missing_from_source(self) -> None:
        self.write_source("output.xml", "keep")
        sync_once(make_config(self.source, self.destination), logger=lambda _message: None)
        stale = self.destination / "old.txt"
        stale.write_text("stale", encoding="utf-8")

        stats = sync_once(make_config(self.source, self.destination, delete=True), logger=lambda _message: None)

        self.assertGreaterEqual(stats.deleted, 1)
        self.assertFalse(stale.exists())

    def test_checksum_detects_same_size_content_change(self) -> None:
        self.write_source("same-size.txt", "aaaa")
        sync_once(make_config(self.source, self.destination), logger=lambda _message: None)

        source_file = self.source / "same-size.txt"
        destination_file = self.destination / "same-size.txt"
        source_file.write_text("bbbb", encoding="utf-8")
        source_stat = source_file.stat()
        destination_stat = destination_file.stat()
        os.utime(source_file, (source_stat.st_atime, destination_stat.st_mtime))

        stats = sync_once(
            make_config(self.source, self.destination, checksum=True),
            logger=lambda _message: None,
        )

        self.assertEqual(stats.copied, 1)
        self.assertEqual(destination_file.read_text(encoding="utf-8"), "bbbb")

    def test_blocks_nested_destination(self) -> None:
        nested_destination = self.source / "nested-destination"
        self.write_source("output.xml", "hello")

        with self.assertRaises(ValueError):
            sync_once(make_config(self.source, nested_destination), logger=lambda _message: None)


if __name__ == "__main__":
    unittest.main()

import os
import tempfile
import unittest
from unittest import mock

import bootstrap  # noqa: F401

from xmg_backlight import profile_mixin
from xmg_backlight.profile_mixin import ProfileMixin


class FakeWatcher:
    def __init__(self, *, files=(), directories=()):
        self._files = list(files)
        self._directories = list(directories)
        self.added = []
        self.removed = []

    def files(self):
        return list(self._files)

    def directories(self):
        return list(self._directories)

    def addPath(self, path):
        self.added.append(path)
        self._files.append(path)
        return True

    def removePath(self, path):
        self.removed.append(path)
        if path in self._files:
            self._files.remove(path)
        if path in self._directories:
            self._directories.remove(path)
        return True


class ProfileWatcherTests(unittest.TestCase):
    def test_watches_only_atomic_state_file(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            state_path = os.path.join(temp_dir, "state.json")
            with open(state_path, "w", encoding="utf-8") as handle:
                handle.write("{}\n")
            watcher = FakeWatcher(directories=(temp_dir,))
            harness = type("Harness", (), {"profile_watcher": watcher})()

            with mock.patch.object(profile_mixin, "STATE_PATH", state_path):
                ProfileMixin.watch_profile_paths(harness)

            self.assertEqual(watcher.added, [state_path])
            self.assertEqual(watcher.directories(), [])
            self.assertEqual(watcher.files(), [state_path])

    def test_does_not_churn_an_existing_file_watch(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            state_path = os.path.join(temp_dir, "state.json")
            with open(state_path, "w", encoding="utf-8") as handle:
                handle.write("{}\n")
            watcher = FakeWatcher(files=(state_path,))
            harness = type("Harness", (), {"profile_watcher": watcher})()

            with mock.patch.object(profile_mixin, "STATE_PATH", state_path):
                ProfileMixin.watch_profile_paths(harness)

            self.assertEqual(watcher.added, [])
            self.assertEqual(watcher.removed, [])


if __name__ == "__main__":
    unittest.main()

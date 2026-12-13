"""Tests for layered template store, authoring, and offline bundle export/import."""

from __future__ import annotations

import io
import os
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from prompt_library import config, store


class TestStoreAndBundle(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / "repo"
        self.repo.mkdir()
        (self.repo / ".git").mkdir()
        self.env = mock.patch.dict(
            os.environ,
            {"PROMPT_LIBRARY_HOME": os.path.join(self.tmp.name, "data")},
            clear=False,
        )
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_layered_precedence_and_authoring(self) -> None:
        builtins = store.load_builtin_templates()
        self.assertEqual(len(builtins), 8)
        self.assertEqual(len(store.collect_templates(scope="builtin")[0]), 8)
        self.assertEqual(store.collect_templates(scope="user")[0], [])
        self.assertEqual(store.collect_templates(scope="project", cwd=str(self.repo))[0], [])

        # Fork built-in to user scope -> user overrides builtin
        user_path = store.fork_template("code-review", scope="user", cwd=str(self.repo))
        self.assertTrue(user_path.exists())
        tpl = store.get_template("code-review", cwd=str(self.repo))
        assert tpl is not None
        self.assertEqual(tpl.scope, "user")

        # Fork to project scope -> project overrides user
        proj_path = store.fork_template("code-review", scope="project", cwd=str(self.repo))
        self.assertTrue(proj_path.exists())
        tpl2 = store.get_template("code-review", cwd=str(self.repo))
        assert tpl2 is not None
        self.assertEqual(tpl2.scope, "project")

        # Filtering by tag and query
        all_tpls, errs = store.collect_templates(cwd=str(self.repo))
        self.assertEqual(errs, [])
        self.assertGreaterEqual(len(store.filter_templates(all_tpls, tag="review")), 1)
        self.assertGreaterEqual(len(store.filter_templates(all_tpls, query="root cause")), 1)
        self.assertIsNone(store.get_template("nonexistent", cwd=str(self.repo)))

        # Create, duplicate protection, delete, invalid inputs
        created = store.create_template("my-tpl", scope="user", tags=["ops"], cwd=str(self.repo))
        self.assertTrue(created.exists())
        with self.assertRaises(FileExistsError):
            store.create_template("my-tpl", scope="user", cwd=str(self.repo))
        with self.assertRaises(ValueError):
            store.create_template("BAD ID!", scope="user")
        with self.assertRaises(ValueError):
            store.create_template("ok-id", scope="builtin")
        with self.assertRaises(KeyError):
            store.fork_template("missing-id")
        with self.assertRaises(ValueError):
            store.fork_template("code-review", new_id="BAD ID")
        with self.assertRaises(FileExistsError):
            store.fork_template("code-review", scope="user")

        # Parse error in directory is reported cleanly without crashing
        (config.user_templates_dir() / "broken.md").write_text("no frontmatter", encoding="utf-8")
        _, uerrs = store.collect_templates(scope="user")
        self.assertEqual(len(uerrs), 1)
        (config.user_templates_dir() / "broken.md").unlink()

        deleted = store.delete_template("my-tpl", scope="user")
        self.assertEqual(deleted, created)
        with self.assertRaises(FileNotFoundError):
            store.delete_template("my-tpl", scope="user")

    def test_offline_export_and_import_tar_and_dir(self) -> None:
        store.create_template("alpha", scope="user", tags=["team"])
        store.create_template("beta", scope="user", tags=["other"])

        # Export to tar.gz and dir
        tar_path = Path(self.tmp.name) / "pack.tar.gz"
        exp_ids = store.export_bundle(tar_path, scope="user")
        self.assertEqual(exp_ids, ["alpha", "beta"])

        dir_path = Path(self.tmp.name) / "pack-dir"
        exp_dir = store.export_bundle(dir_path, scope="user", tag="team")
        self.assertEqual(exp_dir, ["alpha"])

        # Import skips existing without overwrite, then overwrites with overwrite=True
        res_skip = store.import_bundle(tar_path, scope="user", overwrite=False)
        self.assertEqual(res_skip["skipped"], ["alpha", "beta"])
        res_ow = store.import_bundle(dir_path, scope="project", overwrite=True, cwd=str(self.repo))
        self.assertEqual(res_ow["imported"], ["alpha"])

        # Archive with unsafe path traversal, non-md file, and invalid template
        tricky = Path(self.tmp.name) / "tricky.tar.gz"
        with tarfile.open(tricky, "w:gz") as tf:
            for name, body in (
                ("ignore.txt", b"hi"),
                ("../evil.md", b"---\nid: evil\n---\nbody\n"),
                ("broken.md", b"no frontmatter"),
            ):
                info = tarfile.TarInfo(name=name)
                info.size = len(body)
                tf.addfile(info, io.BytesIO(body))
        res_bad = store.import_bundle(tricky, scope="user")
        self.assertEqual(len(res_bad["errors"]), 2)

        with self.assertRaises(FileNotFoundError):
            store.import_bundle(Path(self.tmp.name) / "does-not-exist.zip")


if __name__ == "__main__":
    unittest.main()

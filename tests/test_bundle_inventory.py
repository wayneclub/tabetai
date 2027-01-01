"""Developer staging admits only explicitly selected tracked regular files."""
from pathlib import Path
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import build_skill_bundle as bundle


class BundleInventoryTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.parent = Path(self.folder.name)
        self.root = self.parent / "checkout"
        self.root.mkdir()
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        self.food = {"food.db": b"reviewed fixture database", "food-manifest.json": b"reviewed fixture manifest"}
        files = {"LICENSE":b"fixture", "requirements.txt":b"fixture", "VERSION":b"2.0.0\n",
                 "integrations/muse/SKILL.md":b"skill", "integrations/muse/FLOW.md":b"flow",
                 "integrations/muse/DESIGN.md":b"design", "integrations/muse/bin/tabelog.py":b"launcher",
                 "integrations/muse/references/example.md":b"reference", "integrations/muse/hooks/example.sh":b"hook",
                 "integrations/muse/assets/tabi/tabi-inline-v3.gif.b64":b"asset",
                 "src/tabetai/__init__.py":b"code", "src/tabetai/localization/example.py":b"localization",
                 **{f"src/tabetai/knowledge/{k}":v for k,v in self.food.items()}}
        for name,data in files.items():
            path=self.root/name; path.parent.mkdir(parents=True,exist_ok=True); path.write_bytes(data)
        (self.root/".gitignore").write_text(".env\n*.har\ntabetai-*.json\n__pycache__/\n")
        self.git("add",".")

    def git(self,*args):
        return subprocess.run(["git","-C",str(self.root),*args],check=True,capture_output=True).stdout

    def build(self,out):
        with patch.object(bundle,"ROOT",self.root), patch.object(bundle,"_verify_food_database",return_value=self.food):
            bundle.build(out,host="muse")

    def test_ignored_private_files_and_symlink_bytes_never_ship(self):
        outside=self.parent/"synthetic.txt"; outside.write_text("synthetic outside fixture")
        (self.root/"src/tabetai/.env").write_text("synthetic ignored fixture")
        (self.root/"src/tabetai/synthetic.har").symlink_to(outside)
        (self.root/"integrations/muse/assets/tabetai-user.json").write_text("synthetic private fixture")
        out=self.parent/"bundle"; self.build(out)
        manifest=json.loads((out/"MANIFEST.json").read_text())["files"]
        self.assertEqual(set(manifest),{"LICENSE","requirements.txt","VERSION","SKILL.md","FLOW.md","DESIGN.md",
            "bin/tabelog.py","references/example.md","hooks/example.sh","assets/tabi/tabi-inline-v3.gif.b64",
            "lib/tabetai/__init__.py","lib/tabetai/localization/example.py","lib/tabetai/knowledge/food.db",
            "lib/tabetai/knowledge/food-manifest.json"})
        self.assertFalse((out/"lib/tabetai/.env").exists())
        self.assertFalse((out/"lib/tabetai/synthetic.har").exists())
        self.assertFalse((out/"assets/tabetai-user.json").exists())

    def test_new_regular_source_must_be_explicitly_staged(self):
        path=self.root/"src/tabetai/new_module.py"; path.write_text("synthetic module")
        out=self.parent/"unstaged"
        with self.assertRaisesRegex(ValueError,"Stage new install files"):
            self.build(out)
        self.assertFalse(out.exists())
        self.git("add","src/tabetai/new_module.py")
        self.build(out)
        self.assertEqual((out/"lib/tabetai/new_module.py").read_text(),"synthetic module")

    def test_tracked_symlink_rejected_before_output(self):
        outside=self.parent/"synthetic.txt"; outside.write_text("synthetic outside fixture")
        link=self.root/"src/tabetai/linked.py"; link.symlink_to(outside)
        self.git("add","src/tabetai/linked.py")
        out=self.parent/"bundle"
        with self.assertRaisesRegex(ValueError,"Nonregular or unmerged"):
            self.build(out)
        self.assertFalse(out.exists())

    def test_working_directory_symlink_cannot_read_outside_tracked_path(self):
        linked=self.root/"src/tabetai/localization"
        outside=self.parent/"synthetic-dir"; outside.mkdir(); (outside/"example.py").write_text("synthetic outside fixture")
        shutil.rmtree(linked); linked.symlink_to(outside,target_is_directory=True)
        # Ignore the synthetic replacement name so the independent no-follow
        # path gate, not only the untracked-source fence, is exercised.
        ignore=self.root/".gitignore"
        ignore.write_text(ignore.read_text()+"src/tabetai/localization\n")
        out=self.parent/"bundle"
        with self.assertRaisesRegex(ValueError,"Missing or linked tracked install path"):
            self.build(out)
        self.assertFalse(out.exists())

    def test_tracked_missing_file_does_not_create_partial_bundle(self):
        (self.root/"src/tabetai/localization/example.py").unlink()
        out=self.parent/"bundle"
        with self.assertRaisesRegex(ValueError,"Missing or linked tracked install path"):
            self.build(out)
        self.assertFalse(out.exists())

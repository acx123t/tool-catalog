"""Offline acceptance tests. All paths, names and projects are synthetic."""
import concurrent.futures
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "tool-catalog" / "scripts" / "catalog.py"
sys.path.insert(0, str(CLI.parent))
import registry


class ToolCatalogTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="tc-qa-")
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.home = self.base / "private"
        self.project = self.base / "projects" / "虚构工程"
        self.box = self.project / "tools"
        self.box.mkdir(parents=True)
        self.other = self.base / "elsewhere"
        self.other.mkdir()

    def call(self, *arguments, fail=False):
        cp = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(CLI),
                             "--data", str(self.home), *map(str, arguments), "--json"],
                            cwd=self.other, capture_output=True, encoding="utf-8", timeout=25)
        if fail:
            self.assertNotEqual(cp.returncode, 0)
            return cp.stderr
        self.assertEqual(cp.returncode, 0, cp.stderr)
        return json.loads(cp.stdout)

    def search(self, *words):
        return self.call("search", *words)["matches"]

    def register(self, uid, path, *options):
        return self.call("register", uid, "--path", path, "--name", "像素检查",
                         "--purpose", "仅统计像素尺寸", "--tags", "图像,长宽,分辨率", *options)

    def test_discover_from_another_cwd_and_no_execution(self):
        self.call("source", "workspace", self.project.parent)
        out = self.other / "ran"
        f = self.box / "resize_image.py"
        f.write_text("from pathlib import Path\nPath('ran').touch()", encoding="utf-8")
        hit = self.search("需要调整尺寸")[0]
        self.assertEqual(hit["state"], "待核验")
        self.assertEqual(self.call("show", hit["id"])["path"], str(f))
        self.assertEqual(self.call("source", "tools", self.box)["count"], 1)
        self.assertFalse(out.exists())
        self.assertNotIn("touch()", (self.home / "registry.json").read_text(encoding="utf-8"))

    def test_new_skill_and_metadata_refresh(self):
        self.call("source", "project", self.project)
        skill = self.project / ".agents" / "skills" / "photo-frame" / "SKILL.md"
        skill.parent.mkdir(parents=True)
        skill.write_text("---\nname: photo-frame\ndescription: 自动修复图片边框\n---\nBODY_SENTINEL", encoding="utf-8")
        result = self.search("给我修复图片边框")
        self.assertEqual(result[0]["kind"], "Skill")
        skill.write_text("---\nname: photo-frame\ndescription: 自动修复图片阴影和高光\n---\n", encoding="utf-8")
        self.assertEqual(self.search("修复图片阴影")[0]["id"], result[0]["id"])
        self.assertNotIn("BODY_SENTINEL", (self.home / "registry.json").read_text(encoding="utf-8"))

    def test_promote_learn_and_retire(self):
        f = self.box / "frames.py"
        f.touch()
        self.call("source", "tools", self.box)
        self.register("pixel-probe", f, "--aliases", "检查大小", "--state", "可复用")
        self.assertEqual(len(self.call("list")), 1)
        self.call("learn", "pixel-probe", "格子有多大,格子有多大")
        self.assertEqual(self.search("我想知道格子有多大")[0]["id"], "pixel-probe")
        self.assertEqual(self.call("show", "pixel-probe")["aliases"], ["检查大小", "格子有多大"])
        self.assertEqual(self.call("list", "--pending"), [])
        self.call("retire", "pixel-probe")
        self.assertFalse(self.search("格子有多大"))
        self.assertEqual(self.call("sync")["added"], 0)
        self.call("register", "pixel-probe", "--state", "需适配")
        self.assertEqual(self.search("分辨率")[0]["state"], "需适配")

    def test_missing_changed_and_moved(self):
        f = self.box / "probe.py"
        f.touch()
        self.register("pixel", f, "--proof", "样例通过", "--state", "可复用")
        f.write_text("updated", encoding="utf-8")
        self.assertEqual(self.search("分辨率")[0]["availability"], "changed")
        self.call("check", fail=True)
        self.call("register", "pixel", "--proof", "新样例通过")
        self.assertFalse(self.call("check")["review"])
        target = self.box / "new-probe.py"
        f.rename(target)
        self.assertEqual(self.search("分辨率")[0]["availability"], "missing")
        obj = self.call("register", "pixel", "--path", target)
        self.assertNotIn("proof", obj)
        self.assertEqual(obj["availability"], "present")
        self.assertEqual(obj["state"], "待核验")

    def test_idempotent_and_no_raw_query_storage(self):
        self.call("source", "tools", self.box)
        db = self.home / "registry.json"
        before = db.stat().st_mtime_ns
        self.assertFalse(self.search("unrelatedwinterquery"))
        self.assertEqual(db.stat().st_mtime_ns, before)
        self.assertNotIn("unrelatedwinterquery", db.read_text(encoding="utf-8"))

    def test_bad_reference_and_damaged_input(self):
        self.call("register", "live", "--via", "example-plugin", "--name", "形状投影",
                  "--tags", "形状", "--purpose", "轮廓投影")
        db = self.home / "registry.json"
        saved = db.read_bytes()
        self.call("register", "live", "--related", "bad-id", fail=True)
        self.assertEqual(db.read_bytes(), saved)
        db.write_bytes(b"{")
        self.call("sync", fail=True)
        self.assertEqual(db.read_bytes(), b"{")

    def test_priority_and_suggestions(self):
        a, b = self.box / "a.py", self.box / "b.py"
        a.touch()
        b.touch()
        self.register("size", a)
        self.register("tiles", b, "--aliases", "把图片切成格子", "--related", "size")
        hits = self.search("长宽相同，把图片切成格子")
        self.assertEqual(hits[0]["id"], "tiles")
        self.assertEqual(self.call("show", "tiles")["suggestions"][0]["id"], "size")

    def test_scope_and_sensitive_names_are_filtered_before_io(self):
        for name in ("private_key.py", "credential-cache", "Cookies", ".env", "profiles", "token.json"):
            self.assertFalse(registry.safe_name(name))
            with self.assertRaises(ValueError):
                registry.canonical(self.box / name)
        dep = self.box / "node_modules"
        dep.mkdir()
        (dep / "garbage.py").touch()
        self.assertEqual(self.call("source", "tools", self.box)["count"], 0)
        self.assertFalse(self.search("garbage"))

    def test_relative_data_inside_skill_refused(self):
        p = subprocess.run([sys.executable, "-I", "-B", str(CLI), "--data",
                            str(CLI.parent / "private-test"), "sync"], cwd=self.other,
                           capture_output=True)
        self.assertNotEqual(p.returncode, 0)
        self.assertFalse((CLI.parent / "private-test").exists())

    def test_concurrent_registration(self):
        def create(i):
            f = self.box / f"probe{i}.py"
            f.touch()
            self.register(f"pixel-{i}", f)
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(create, range(6)))
        self.assertEqual(self.call("check")["count"], 6)

    def test_declared_name_multiline_and_refresh(self):
        self.call("source", "skills", self.box)
        file = self.box / "故障排检" / "SKILL.md"
        file.parent.mkdir()
        for i, marker in enumerate((">-", "|", ">")):
            name = f"audio-audit-{i}"
            file.write_text(f"---\nname: {name}\ndescription: {marker}\n  复查音频。\n  多声道录音是否反相\n---\n", encoding="utf-8")
            row = self.search("多声道录音是否反相")[0]
            self.assertEqual(self.search(name)[0]["id"], row["id"])
            self.assertIn(name, self.call("show", row["id"])["aliases"])

    def test_promotion_preserves_project_and_learned_terms(self):
        self.call("source", "workspace", self.project.parent)
        file = self.box / "样书" / "抽取行号.py"
        file.parent.mkdir()
        file.touch()
        uid = self.search("抽取行号")[0]["id"]
        self.call("learn", uid, "页码定位")
        self.call("register", "line-map", "--path", file, "--name", "行号索引",
                  "--tags", "索引,行号", "--purpose", "抽取正文行号")
        row = self.search("页码定位")[0]
        self.assertEqual(row["id"], "line-map")
        self.assertEqual(row["project"], "虚构工程")

    @unittest.skipUnless(sys.platform == "win32", "Windows directory junction")
    def test_windows_directory_junction(self):
        (self.other / "hidden.py").touch()
        link = self.box / "redirect"
        subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                        "New-Item -ItemType Junction -Path 'redirect' -Target '../../..\\elsewhere' | Out-Null"],
                       cwd=self.box, check=True, capture_output=True)
        self.assertTrue(link.is_dir())
        self.assertEqual(self.call("source", "tools", self.box)["count"], 0)
        self.assertTrue((self.other / "hidden.py").is_file())

    def test_omitted_links(self):
        target = self.other / "dummy.py"
        target.touch()
        try:
            (self.box / "redirect.py").symlink_to(target)
        except OSError:
            self.skipTest("Host does not permit symlink creation")
        self.assertEqual(self.call("source", "tools", self.box)["count"], 0)


if __name__ == "__main__":
    unittest.main()

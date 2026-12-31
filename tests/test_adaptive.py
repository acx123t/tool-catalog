"""End-to-end personalization tests. Only synthetic temporary projects are used."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

CLI = Path(__file__).resolve().parents[1] / "tool-catalog" / "scripts" / "catalog.py"


class LearningTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="catalog-personal-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.data = self.root / "local"
        self.a, self.b = self.root / "studio-one", self.root / "studio-two"
        for p in (self.a, self.b):
            (p / "tools").mkdir(parents=True)

    def cli(self, *args, cwd=None, plan=None, expected=0, default=False):
        env = {**os.environ, "HOME": str(self.root), "USERPROFILE": str(self.root),
               "CODEX_HOME": str(self.root / "clean-host")}
        options = [] if default else ["--data", self.data]
        command = [sys.executable, "-I", "-B", "-X", "utf8", CLI, *options, *args, "--json"]
        result = subprocess.run(list(map(str, command)), cwd=cwd or self.a, timeout=20,
                                env=env, capture_output=True, text=True, encoding="utf-8",
                                input=json.dumps(plan, ensure_ascii=False) if plan is not None else None)
        self.assertEqual(result.returncode, expected, (args, result.stdout, result.stderr))
        return json.loads(result.stdout) if result.stdout else None

    def add(self, uid, category="常用", *extra):
        return self.cli("register", uid, "--via", "synthetic-" + uid, "--name", "素材" + uid,
                        "--purpose", "离线样例", "--tags", "预览,核验", "--category", category,
                        "--state", "可复用", *extra)

    def test_first_query_discovers_project_and_requests_ai_review(self):
        (self.a / "tools" / "cad_preview.py").touch()
        first = self.cli("search", "cad", default=True)
        self.assertTrue(first["review_due"])
        self.assertEqual(first["matches"][0]["category"], self.a.name)
        self.assertFalse(self.data.exists())
        self.assertFalse((self.a / "registry.json").exists())
        self.assertEqual(self.cli("sync", default=True)["added"], 0)

    def test_first_use_new_categories_and_future_tools(self):
        (self.a / "frame.step").touch()
        (self.a / "tools" / "dwg_check.py").touch()
        (self.b / "tools" / "invoice_print.ps1").touch()
        init = self.cli("init", "--project", self.a, "--project", self.b, "--inventory")
        self.assertEqual(set(init["categories"]), {self.a.name, self.b.name})
        self.assertEqual(init["project_hints"][0]["extensions"][".step"], 1)
        rules = {"categories": [{"name": "结构制图", "tags": ["CAD", "dwg", "dxf"]},
                                 {"name": "票据管理", "tags": ["invoice"]}]}
        preview = self.cli("organize", plan=rules)
        self.assertEqual(len(preview["moves"]), 2)
        self.assertFalse(preview["applied"])
        self.assertEqual(self.cli("history")["revision"], 0)
        self.assertTrue(self.cli("organize", "--apply", plan=rules)["applied"])
        self.assertFalse(self.cli("organize", "--apply", plan=rules)["changed"])
        (self.b / "tools" / "dxf_preview.py").touch()
        hits = self.cli("search", "CAD", cwd=self.b)["matches"]
        self.assertEqual({x["name"] for x in hits}, {"dwg_check", "dxf_preview"})
        self.assertTrue(all(x["category"] == "结构制图" for x in hits))
        self.assertTrue(self.cli("audit")["review_due"])
        self.assertEqual(self.cli("list", "--category", "票据管理")[0]["name"], "invoice_print")

    def test_same_query_different_projects_and_no_search_bias(self):
        self.add("left", "打印", "--aliases", "打印预览")
        self.add("right", "雕刻")
        for i in range(4):
            self.assertEqual(self.cli("search", "预览")["matches"][0]["id"], "left")
        self.assertEqual(self.cli("audit")["observations"], 0)
        self.cli("feedback", "right", "success", "--event", "once")
        self.assertFalse(self.cli("feedback", "right", "success", "--event", "once")["recorded"])
        for _ in range(2):
            self.cli("feedback", "right", "success")
        for _ in range(3):
            self.cli("feedback", "left", "success", cwd=self.b)
        for folder, best in ((self.a, "right"), (self.b, "left")):
            hit = self.cli("search", "预览", "--explain", cwd=folder / "tools")["matches"][0]
            self.assertEqual(hit["id"], best)
            self.assertGreater(hit["ranking"]["project"], 0)
            self.assertLessEqual(hit["ranking"]["factor"], 1.12)
        self.assertEqual(self.cli("search", "预览", "--neutral")["matches"][0]["id"], "left")
        self.assertEqual(self.cli("search", "打印预览")["matches"][0]["id"], "left")
        self.assertEqual(self.cli("search", "素材left", "--explain")["matches"][0]["ranking"]["factor"], 1)

    def test_failure_does_not_penalize_domain(self):
        self.add("broken")
        for _ in range(3):
            self.cli("feedback", "broken", "failure")
        report = self.cli("audit")
        self.assertLess(report["tool_weights"]["broken"], 0)
        self.assertEqual(report["categories"]["常用"]["user"], 0)
        self.assertEqual(report["categories"]["常用"]["project"], 0)

    def test_explicit_correction_and_rollback_keep_new_records(self):
        self.add("left", "剪辑")
        self.add("right", "剪辑")
        correction = self.cli("feedback", "right", "corrected", "--instead-of", "left",
                              "--category", "舞台控制", "--signal", "预览")
        self.assertTrue(correction["audit"]["applied"])
        self.assertEqual(self.cli("show", "right")["category"], "舞台控制")
        self.assertEqual(self.cli("search", "预览")["matches"][0]["id"], "right")
        self.add("third")
        self.cli("learn", "right", "后续补录")
        rollback = self.cli("rollback")
        self.assertTrue(rollback["paused"])
        self.assertEqual(self.cli("show", "right")["category"], "剪辑")
        self.assertEqual(self.cli("search", "后续补录")["matches"][0]["id"], "right")
        self.assertEqual(self.cli("audit")["tool_weights"], {})
        self.assertEqual(self.cli("check")["count"], 3)
        self.cli("feedback", "left", "success", expected=1)
        self.assertTrue(self.cli("history")["paused"])
        self.cli("resume")
        self.assertTrue(self.cli("feedback", "left", "success")["recorded"])
        self.assertEqual(self.cli("show", "right")["category"], "剪辑")
        self.cli("rollback", 1)
        self.assertEqual(self.cli("show", "right")["category"], "舞台控制")

    def test_two_concordant_votes_and_explicit_reorganization(self):
        self.add("left")
        self.add("right")
        self.cli("feedback", "right", "success", "--category", "质检")
        self.cli("feedback", "left", "success")
        self.assertEqual(self.cli("show", "right")["category"], "常用")
        self.cli("feedback", "right", "success", "--category", "质检")
        self.assertEqual(self.cli("show", "right")["category"], "质检")
        plan = {"categories": [{"name": "排版", "ids": ["right", "left"]}]}
        self.cli("organize", "--apply", plan=plan)
        self.cli("audit", "--apply")
        self.assertEqual(self.cli("show", "right")["category"], "排版")
        self.assertEqual(self.cli("show", "left")["category"], "排版")
        self.assertEqual(self.cli("rollback")["restored"], 1)
        self.assertEqual(self.cli("show", "right")["category"], "质检")

    def test_protected_replay_blocks_loss_of_top_three(self):
        for uid in ("aa", "bb", "cc", "dd"):
            self.add(uid)
        self.cli("feedback", "cc", "success", "--signal", "预览")
        for _ in range(3):
            self.cli("feedback", "cc", "failure")
        candidate = self.cli("audit", "--apply", expected=2)
        self.assertIn("cc", candidate["proposal"]["lost"])
        self.assertFalse(candidate["proposal"]["applied"])
        self.assertEqual(self.cli("history")["revision"], 0)
        self.assertEqual(len(self.cli("search", "预览")["matches"]), 4)

    def test_category_merge_is_previewed_and_undoable(self):
        self.add("small", "旧域")
        self.add("large", "旧域")
        split = {"categories": [{"name": "首轮", "ids": ["small"], "tags": ["打样"]},
                                {"name": "终检", "ids": ["large"], "tags": ["验货"]}]}
        self.cli("organize", "--apply", plan=split)
        self.cli("organize", "--apply", plan={"categories": [], "remove_groups": ["终检"]},
                 expected=1)
        merge = {"categories": [{"name": "货检", "ids": ["small", "large"], "tags": ["打样", "验货"]}],
                 "remove_groups": ["首轮", "终检"]}
        self.assertEqual(len(self.cli("organize", plan=merge)["moves"]), 2)
        self.cli("organize", "--apply", plan=merge)
        self.assertEqual(set(self.cli("audit")["categories"]), {"货检"})
        self.cli("rollback")
        self.assertEqual(set(self.cli("audit")["categories"]), {"首轮", "终检"})

    def test_duplicate_project_titles_stay_distinct(self):
        for folder, suffix in ((self.a, ".svg"), (self.b, ".stp")):
            p = folder / "记录"
            (p / "tools").mkdir(parents=True)
            (p / "tools" / "demo.py").touch()
            (p / ("model" + suffix)).touch()
        first = self.cli("init", "--project", self.a / "记录", "--project", self.b / "记录", "--inventory")
        locations = {row["project"]: row["extensions"] for row in first["project_hints"]}
        self.assertEqual(len(first["categories"]), 2)
        self.assertEqual(len(locations), 2)
        for item in first["inventory"]:
            f = Path(self.cli("show", item["id"])["path"])
            self.assertEqual(locations[item["project"]], {".svg" if self.a in f.parents else ".stp": 1})

    def test_scene_independent_discovery_preserves_history_on_promotion(self):
        (self.a / "tools" / "foam_press.py").touch()
        self.cli("init", "--project", self.a)
        uid = self.cli("list")[0]["id"]
        self.cli("feedback", uid, "corrected", "--category", "压模")
        self.cli("register", "press", "--name", "压机", "--path", self.a / "tools" / "foam_press.py",
                 "--tags", "压机,模具", "--purpose", "制作模型")
        self.assertEqual(self.cli("show", "press")["category"], "压模")
        report = self.cli("audit")
        self.assertGreater(report["tool_weights"]["press"], 0)
        self.assertEqual(report["accepted"]["press"], 1)
        self.cli("rollback")
        self.assertEqual(self.cli("show", "press")["name"], "压机")
        self.assertEqual(self.cli("check")["count"], 1)

    def test_bad_plans_unknown_signals_and_raw_text(self):
        self.add("plain")
        plan = {"categories": [{"name": "器材", "ids": ["plain", "plain"]}]}
        self.cli("organize", "--apply", plan=plan, expected=1)
        self.cli("feedback", "plain", "success", "--signal", "NeverRecordThis", expected=1)
        self.cli("feedback", "plain", "success", "--event", "NeverRecordThis")
        self.cli("search", "DoNotStoreThisPrompt")
        self.cli("rollback", 999, expected=1)
        for f in self.data.glob("*.json"):
            text = f.read_text(encoding="utf-8")
            self.assertNotIn("NeverRecordThis", text)
            self.assertNotIn("DoNotStoreThisPrompt", text)
        self.assertEqual(self.cli("history")["revision"], 0)


if __name__ == "__main__":
    unittest.main()

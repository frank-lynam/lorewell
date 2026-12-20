"""`lorewell code`: a lore of a code base's own code, with no model: definitions, who refers to them, idioms."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from test_lorewell import run  # noqa: E402

# a made-up language, as a database's code comes out of it: one object per file, ROOT/TYPE/NAME.EXT, no git
PATTERNS = {".dbx": [{"kind": "function", "re": r"(?i)^\s*Function\s+(?P<name>\w+)\s*\("},
                     {"kind": "procedure", "re": r"(?i)^\s*Procedure\s+(?P<name>\w+)\s*\("}]}
FILES = {
    "Lib/LIMITS.dbx": "/* Checks an order against the customer's credit limit. */\nFunction check_limit(&rec)\n"
                      "   Fetch(\"SELECT LIMIT FROM CUST\", &limit);\n   If &rec.Qty() > &limit Then\n"
                      "      Fail(\"Over the limit\");\n   End-If;\nEnd-Function;\n",
    "Events/ORDER.QTY.Change.dbx": "If &q > 0 Then\n   check_limit(&rec);\nElse\n   Fail(\"Quantity must be positive\");\n"
                                   "End-If;\n",
    "Events/ORDER.Save.dbx": "Fetch(\"SELECT 'Y' FROM ITEM\", &ok);\nIf None(&ok) Then\n   Fail(\"Unknown item\");\nEnd-If;\n",
    "Lib/PRICE.dbx": "-- The price, with the discount.\nProcedure price(&rec)\n   Fetch(\"SELECT DISC FROM CUST\", &d);\n"
                     "End-Procedure;\n",
}


class CodeLoreTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        src = cls.tmp / "ws" / "src"
        for rel, text in FILES.items():
            (src / rel).parent.mkdir(parents=True, exist_ok=True)
            (src / rel).write_text(text)
        (cls.tmp / "ws" / ".lore-workspace").mkdir()
        (cls.tmp / "ws" / ".lore-workspace" / "manifest.json").write_text(json.dumps(
            {"src/Lib/LIMITS.dbx": {"type": "Lib", "name": "LIMITS", "hash": "x", "at": "2026-12-01 09:00:00"}}))
        (cls.tmp / "p.json").write_text(json.dumps(PATTERNS))
        cls.lore = cls.tmp / "orders.lore.db"
        code, cls.out = run("code", str(src), "--name", "orders", "--patterns", str(cls.tmp / "p.json"),
                            "-o", str(cls.lore), "--source", str(cls.tmp / "pack"))
        assert code == 0, cls.out

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def test_definitions_and_who_refers_to_them(self):
        code, out = run("symbol", "check_limit", lore=self.lore)
        self.assertIn("credit limit", out)                         # the comment above it is its doc
        self.assertIn("Referred to from", out)
        self.assertIn("ORDER.QTY.Change (Events/ORDER.QTY.Change.dbx:2)", out)
        code, out = run("symbol", "price", lore=self.lore)
        self.assertIn("(procedure)", out)
        self.assertIn("The price, with the discount.", out)

    def test_a_file_with_no_definitions_is_an_object(self):
        code, out = run("symbol", "ORDER.Save", lore=self.lore)
        self.assertEqual(code, 0, out)
        self.assertIn("(object)", out)
        self.assertIn("Unknown item", out)

    def test_idioms_are_counted_with_real_examples(self):
        code, out = run("show", "idioms", lore=self.lore)
        self.assertIn("Fetch: 3 calls in 3 files", out)
        self.assertIn("Fail: 3 calls in 3 files", out)
        self.assertNotIn("check_limit:", out)                      # defined here: a symbol, not an idiom
        code, out = run("examples", "--symbol", "Fetch", lore=self.lore)
        self.assertIn("SELECT DISC FROM CUST", out)
        self.assertIn("SELECT LIMIT FROM CUST", out)
        code, out = run("cheatsheet", lore=self.lore)
        self.assertIn("Most used here: F", out)

    def test_search_by_what_it_does(self):
        code, out = run("search", "credit", "limit", lore=self.lore)
        self.assertIn("check_limit", out.splitlines()[0])

    def test_history_without_git_from_the_pull_record_or_a_command(self):
        code, out = run("show", "Lib/LIMITS.dbx", lore=self.lore)
        self.assertIn("pulled from the database 2026-12-01 09:00:00 (Lib LIMITS)", out)
        lore = self.tmp / "h.lore.db"
        code, out = run("code", str(self.tmp / "ws" / "src"), "--patterns", str(self.tmp / "p.json"), "-o", str(lore),
                        "--history", f"{sys.executable} -c \"import sys; print('changed by', sys.argv[1])\" {{path}}")
        self.assertEqual(code, 0, out)
        code, out = run("show", "Lib/PRICE.dbx", lore=lore)
        self.assertIn("changed by Lib/PRICE.dbx", out)

    def test_python_by_ast_with_git_history(self):
        repo = self.tmp / "py"
        repo.mkdir()
        (repo / "mod.py").write_text('"""A module."""\nimport json\n\n\nclass Box:\n    def put(self, x):\n'
                                     '        """Put x in."""\n        return json.dumps(x)\n\n\n'
                                     'def use():\n    a = json.dumps(2)\n    return Box().put(1), a, json.dumps(3)\n')
        (repo / "tests").mkdir()
        (repo / "tests" / "test_mod.py").write_text("from mod import Box\n\nassert Box().put(1) == '1'\n")
        g = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
        subprocess.run(g + ["init", "-q"], check=True)
        subprocess.run(g + ["add", "."], check=True)
        subprocess.run(g + ["commit", "-qm", "the box arrives"], check=True)
        lore = self.tmp / "py.lore.db"
        code, out = run("code", str(repo), "-o", str(lore))
        self.assertEqual(code, 0, out)
        self.assertIn("history: git", out)
        code, out = run("symbol", "Box.put", lore=lore)
        self.assertIn("def put(self, x)", out)
        self.assertIn("Put x in.", out)
        self.assertIn("use (mod.py:13)", out)
        code, out = run("examples", "--symbol", "Box.put", lore=lore)
        self.assertIn("assert Box().put(1)", out)                  # the test that runs it
        code, out = run("show", "mod.py", lore=lore)
        self.assertIn("the box arrives", out)
        code, out = run("examples", "--symbol", "json.dumps", lore=lore)
        self.assertIn("json.dumps", out)

    def test_bad_patterns_are_refused(self):
        bad = self.tmp / "bad.json"
        bad.write_text(json.dumps({".dbx": [{"kind": "routine", "re": "x"}]}))
        code, out = run("code", str(self.tmp / "ws" / "src"), "--patterns", str(bad), "-o", str(self.tmp / "b.lore.db"))
        self.assertNotEqual(code, 0)
        self.assertIn("each needs a kind", out)


if __name__ == "__main__":
    unittest.main()

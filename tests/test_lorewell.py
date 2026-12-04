"""lorewell: compile a pack source, look things up the way an agent does, keep notes, and install the skill
folder that hobkin and Claude Code read. Standard library only: python3 -m unittest discover tests"""

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import lorewell as hl  # noqa: E402

JQ = ROOT / "packs" / "jq"


def run(*args, lore=None, cwd=None, script=None):
    """The command line, as a separate process (as an agent runs it)."""
    env = {**os.environ}
    env.pop("LORE", None)
    if lore:
        env["LORE"] = str(lore)
    r = subprocess.run([sys.executable, str(script or ROOT / "lorewell.py"), *args], capture_output=True,
                       text=True, env=env, cwd=cwd)
    return r.returncode, r.stdout + r.stderr


class LoreTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.lore = cls.tmp / "jq.lore.db"
        cls.result = hl.compile_pack(JQ, cls.lore, log=lambda *_: None)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    # --- compile
    def test_compiles_everything_in_the_source(self):
        r = self.result
        self.assertEqual((r["sections"], r["tools"], r["examples"]), (9, 1, 12))
        self.assertGreaterEqual(r["symbols"], 36)
        self.assertEqual(r["warnings"], 0)
        con = sqlite3.connect(self.lore)
        meta = dict(con.execute("SELECT key, value FROM meta"))
        self.assertEqual(meta["schema"], str(hl.SCHEMA_VERSION))
        self.assertIn("jq essentials", meta["cheatsheet"])

    @unittest.skipUnless(shutil.which("jq"), "jq isn't installed")
    def test_examples_are_checked_by_the_languages_own_tool(self):
        self.assertEqual(self.result["checked"], {"pass": 12, "fail": 0, "error": 0, "unchecked": 0})

    def test_a_wrong_example_fails_the_compile(self):
        if not shutil.which("jq"):
            self.skipTest("jq isn't installed")
        src = self.tmp / "bad"
        shutil.copytree(JQ, src)
        with open(src / "examples.jsonl", "a") as f:
            f.write(json.dumps({"id": "wrong", "code": ".a + 1", "input": '{"a": 1}', "expect": "3"}) + "\n")
        code, out = run("compile", str(src), "-o", str(self.tmp / "bad.lore.db"))
        self.assertEqual(code, 1)
        self.assertIn("example wrong: fail", out)
        self.assertIn("expected:\n    3\n    got:\n    2", out)

    def test_bad_sources_are_refused_with_the_reason(self):
        src = self.tmp / "broken"
        shutil.copytree(JQ, src)
        with open(src / "symbols.jsonl", "a") as f:
            f.write(json.dumps({"name": "x", "kind": "gizmo", "section": "nowhere"}) + "\n")
        with self.assertRaises(hl.LoreError) as e:
            hl.compile_pack(src, self.tmp / "broken.lore.db", log=lambda *_: None)
        self.assertIn("kind 'gizmo'", str(e.exception))
        self.assertIn("section 'nowhere' doesn't exist", str(e.exception))
        self.assertFalse((self.tmp / "broken.lore.db").exists())       # nothing half-built is left behind

    # --- lookup
    def look(self, *args):
        code, out = run(*args, lore=self.lore)
        self.assertEqual(code, 0, out)
        return out

    def test_symbol_exact_and_case_insensitive(self):
        out = self.look("symbol", "map")
        self.assertIn("map(f)", out)
        self.assertIn("examples: map-select", out)
        self.assertIn("map(f)", self.look("symbol", "MAP"))

    def test_a_misspelled_symbol_suggests_the_right_one(self):
        code, out = run("symbol", "mapp", lore=self.lore)
        self.assertEqual(code, 2)
        self.assertIn("did you mean: map", out)

    def test_search_ranks_a_named_symbol_first_and_survives_punctuation(self):
        out = self.look("search", 'sub("a"; "b")')
        self.assertTrue(out.startswith("symbol: sub"), out)
        self.assertIn("symbol: @csv", self.look("search", "csv"))
        self.assertIn("group_by", self.look("search", "group"))            # prefixes match identifiers
        self.assertIn("nothing for", self.look("search", "zzzqqq"))
        self.assertIn("tool: jq", self.look("search", "--kind", "tool", "raw", "output"))

    def test_toc_show_and_paging(self):
        toc = self.look("toc")
        self.assertIn("Paths: .foo, .[n], .[]  [basics/paths]", toc)
        self.assertIn("[basics/paths]", self.look("toc", "basics"))
        self.assertIn(".[]", self.look("show", "basics/paths"))
        # a long section pages
        lines = "\n".join(f"line {i}" for i in range(200))
        src = self.tmp / "long"
        shutil.copytree(JQ, src)
        with open(src / "sections.jsonl", "a") as f:
            f.write(json.dumps({"id": "long", "title": "Long", "body": lines}) + "\n")
        hl.compile_pack(src, self.tmp / "long.lore.db", check=False, log=lambda *_: None)
        code, out = run("show", "long", lore=self.tmp / "long.lore.db")
        self.assertIn("more: show long --from 80", out)
        self.assertNotIn("line 100", out)
        code, out = run("show", "long", "--from", "80", lore=self.tmp / "long.lore.db")
        self.assertIn("line 100", out)

    def test_examples_tools_cheatsheet_info(self):
        self.assertIn("map(select(.age > 30))", self.look("examples", "--symbol", "select"))
        self.assertIn("--argjson NAME JSON", self.look("tool", "jq"))
        self.assertIn("Cannot index number", self.look("tool", "jq"))
        self.assertIn("`;` not `,`", self.look("cheatsheet"))
        self.assertIn("12 examples", self.look("info"))

    def test_a_lore_of_another_schema_is_refused(self):
        other = self.tmp / "old.lore.db"
        shutil.copyfile(self.lore, other)
        con = sqlite3.connect(other)
        con.execute("UPDATE meta SET value = '0' WHERE key = 'schema'")
        con.commit()
        con.close()
        code, out = run("info", lore=other)
        self.assertEqual(code, 2)
        self.assertIn("Rebuild it from its source", out)

    # --- install, notes
    def test_install_makes_a_skill_folder_that_works_on_its_own(self):
        skills = self.tmp / "skills"
        code, out = run("install", str(self.lore), "--to", str(skills))
        self.assertEqual(code, 0, out)
        folder = skills / "jq-lore"
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["SKILL.md", "jq.lore.db", "lore.py"])
        md = (folder / "SKILL.md").read_text()
        head = md.split("---")[1]
        self.assertIn("name: jq-lore", head)
        desc = next(l for l in head.splitlines() if l.startswith("description:"))
        self.assertTrue(json.loads(desc.split(":", 1)[1]))                 # a quoted (YAML-safe) string
        self.assertLessEqual(len(json.loads(desc.split(":", 1)[1])), 1024)
        self.assertIn('lore.py" COMMAND', md)
        # run from the skill folder, from anywhere, with no LORE set: it finds its own lore
        code, out = run("symbol", "select", script=folder / "lore.py", cwd=self.tmp)
        self.assertEqual(code, 0, out)
        self.assertIn("select(f)", out)
        # a note, kept across a reinstall
        code, out = run("note", "surprising", "thing", "--on", "select", script=folder / "lore.py")
        self.assertEqual(code, 0, out)
        run("install", str(self.lore), "--to", str(skills))
        code, out = run("symbol", "select", script=folder / "lore.py")
        self.assertIn("surprising thing", out)
        self.assertIn("note on select: surprising thing", run("search", "surprising", script=folder / "lore.py")[1])

    def test_install_targets(self):
        ns = lambda **k: type("A", (), {"to": None, "claude": False, "project": None, "hobkin": False, **k})  # noqa
        home = Path.home()
        self.assertEqual(hl.install_dir(ns(claude=True)), home / ".claude" / "skills")
        self.assertEqual(hl.install_dir(ns(project="/p")), Path("/p/.claude/skills"))
        self.assertEqual(hl.install_dir(ns(to="/x")), Path("/x"))

    def test_install_default_is_the_agent_thats_here(self):
        """No destination: hobkin's shared skills if hobkin is here (lorewell is designed for it), else Claude
        Code's, else it asks where."""
        ns = lambda **k: type("A", (), {"to": None, "claude": False, "project": None, "hobkin": False, **k})  # noqa
        home = self.tmp / "home"
        home.mkdir()
        saved = {k: os.environ.get(k) for k in ("HOME", "HOBKIN_HOME")}
        os.environ["HOME"] = str(home)
        os.environ.pop("HOBKIN_HOME", None)
        try:
            with self.assertRaises(hl.LoreError) as e:
                hl.install_dir(ns())
            self.assertIn("--to DIR", str(e.exception))
            (home / ".claude").mkdir()
            self.assertEqual(hl.install_dir(ns()), home / ".claude" / "skills")
            (home / ".hobkins").mkdir()
            self.assertEqual(hl.install_dir(ns()), home / ".hobkins" / "_shared" / "skills")
            os.environ["HOBKIN_HOME"] = str(self.tmp / "hh")
            self.assertEqual(hl.install_dir(ns(hobkin=True)), self.tmp / "hh" / "_shared" / "skills")
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def test_note_by(self):
        """A note says who made it: --by, else the hobkin's id, else the user."""
        lore = hl.Lore(self.lore)
        args = type("A", (), {"text": ["kept", "this"], "on": None, "by": "tess"})
        hl.cmd_note(lore, args)
        self.assertTrue(any("tess" in str(r) for r in lore.notes.all()), lore.notes.all())

    # --- mcp
    def mcp(self, *messages, args=()):
        """Talk to `lorewell mcp` over stdio: the replies, by id."""
        lines = "".join(json.dumps({"jsonrpc": "2.0", **m}) + "\n" for m in messages)
        r = subprocess.run([sys.executable, str(ROOT / "lorewell.py"), "mcp", *(args or [str(self.lore)])],
                           input=lines, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = [json.loads(l) for l in r.stdout.splitlines()]          # stdout holds nothing but JSON-RPC
        return {m["id"]: m for m in out}

    def test_mcp_handshake_tools_and_calls(self):
        init = {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}
        got = self.mcp({"id": 1, "method": "initialize", "params": init},
                       {"method": "notifications/initialized"},
                       {"id": 2, "method": "tools/list"},
                       {"id": 3, "method": "tools/call", "params": {"name": "symbol", "arguments": {"name": "select"}}},
                       {"id": 4, "method": "tools/call", "params": {"name": "symbol", "arguments": {"name": "slect"}}},
                       {"id": 5, "method": "tools/call", "params": {"name": "search",
                                                                     "arguments": {"query": "group", "limit": 3}}},
                       {"id": 6, "method": "ping"}, {"id": 7, "method": "nope"})
        r = got[1]["result"]
        self.assertEqual((r["protocolVersion"], r["serverInfo"]["name"]), ("2025-06-18", "jq-lore"))
        self.assertIn("tools", r["capabilities"])
        names = [t["name"] for t in got[2]["result"]["tools"]]
        self.assertEqual(names, ["cheatsheet", "search", "symbol", "toc", "show", "examples", "tools", "tool",
                                 "note", "info"])
        for t in got[2]["result"]["tools"]:
            self.assertEqual(t["inputSchema"]["type"], "object")
            self.assertTrue(t["description"])
        self.assertFalse(got[3]["result"]["isError"])
        self.assertIn("select(f)", got[3]["result"]["content"][0]["text"])
        self.assertTrue(got[4]["result"]["isError"])                    # a tool error, not a protocol error
        self.assertIn("did you mean: select", got[4]["result"]["content"][0]["text"])
        self.assertIn("group_by", got[5]["result"]["content"][0]["text"])
        self.assertEqual(got[6]["result"], {})
        self.assertEqual(got[7]["error"]["code"], -32601)
        self.assertEqual(len(got), 7)                                   # the notification got no reply

    def test_mcp_an_unknown_protocol_version_gets_ours(self):
        got = self.mcp({"id": 1, "method": "initialize", "params": {"protocolVersion": "2099-01-01"}})
        self.assertEqual(got[1]["result"]["protocolVersion"], hl.MCP_VERSIONS[0])

    def test_mcp_several_lores_take_a_lore_argument(self):
        other_src = self.tmp / "jq2"
        shutil.copytree(JQ, other_src)
        pack = json.loads((other_src / "pack.json").read_text())
        pack["name"], pack["title"] = "jqtwo", "jq two"
        (other_src / "pack.json").write_text(json.dumps(pack))
        hl.compile_pack(other_src, self.tmp / "jqtwo.lore.db", check=False, log=lambda *_: None)
        got = self.mcp({"id": 1, "method": "tools/list"},
                       {"id": 2, "method": "tools/call", "params": {"name": "info", "arguments": {"lore": "jqtwo"}}},
                       {"id": 3, "method": "tools/call", "params": {"name": "info", "arguments": {}}},
                       args=[str(self.lore), str(self.tmp / "jqtwo.lore.db")])
        search = next(t for t in got[1]["result"]["tools"] if t["name"] == "search")
        self.assertEqual(search["inputSchema"]["properties"]["lore"]["enum"], ["jq", "jqtwo"])
        self.assertIn("lore", search["inputSchema"]["required"])
        self.assertIn("jq two", got[2]["result"]["content"][0]["text"])
        self.assertTrue(got[3]["result"]["isError"])

    def test_mcp_from_an_installed_skill(self):
        skills = self.tmp / "skills-mcp"
        hl.install(self.lore, skills)
        r = subprocess.run([sys.executable, str(skills / "jq-lore" / "lore.py"), "mcp"], capture_output=True,
                           text=True, timeout=60, input=json.dumps({"jsonrpc": "2.0", "id": 1,
                                                                    "method": "tools/list"}) + "\n")
        self.assertIn('"name": "symbol"', r.stdout)

    # --- files that come with a lore
    def test_files_ride_in_the_lore_and_land_in_the_skill_folder(self):
        src = self.tmp / "withfiles"
        shutil.copytree(JQ, src)
        (src / "files" / "sub").mkdir(parents=True)
        (src / "files" / "check.sh").write_text("#!/bin/sh\n# runs an example: exit 77 when it can't\n"
                                                 "[ -n \"$SKIP\" ] && exit 77\njq -c -f \"$1\"\n")
        (src / "files" / "check.sh").chmod(0o755)
        (src / "files" / "sub" / "data.json").write_text('{"a": 1}')
        (src / "files" / ".hidden").write_text("not shipped")
        pack = json.loads((src / "pack.json").read_text())
        pack["check"] = {"command": "{pack}/files/check.sh {file}", "ext": ".jq"}
        (src / "pack.json").write_text(json.dumps(pack))
        lore = self.tmp / "withfiles.lore.db"
        if shutil.which("jq"):
            r = hl.compile_pack(src, lore, log=lambda *_: None)            # the check runs the harness from {pack}
            self.assertEqual(r["checked"]["pass"], 12)
        os.environ["SKIP"] = "1"
        try:
            r = hl.compile_pack(src, lore, log=lambda *_: None)
        finally:
            del os.environ["SKIP"]
        self.assertEqual(r["checked"], {"pass": 0, "fail": 0, "error": 0, "unchecked": 12})   # exit 77: skipped
        skills = self.tmp / "skills-files"
        folder = hl.install(lore, skills)
        self.assertEqual(sorted(p.relative_to(folder / "files").as_posix() for p in (folder / "files").rglob("*")
                                if p.is_file()), ["check.sh", "sub/data.json"])
        self.assertTrue(os.access(folder / "files" / "check.sh", os.X_OK))
        md = (folder / "SKILL.md").read_text()
        self.assertIn("`files/check.sh`: runs an example: exit 77 when it can't", md)
        self.assertIn("files: 2", hl.cmd_info(hl.Lore(lore), None))
        # a reinstall replaces the files with the lore's current ones; notes stay
        (folder / "files" / "stray.txt").write_text("x")
        hl.install(lore, skills)
        self.assertFalse((folder / "files" / "stray.txt").exists())

    def test_a_file_path_cant_escape_the_skill_folder(self):
        evil = self.tmp / "evil.lore.db"
        shutil.copyfile(self.lore, evil)
        con = sqlite3.connect(evil)
        con.execute("INSERT OR REPLACE INTO meta VALUES ('files', ?)",
                    (json.dumps([{"path": "../../escaped.txt", "exec": False, "data": "eA=="}]),))
        con.commit()
        con.close()
        with self.assertRaises(hl.LoreError):
            hl.install(evil, self.tmp / "skills-evil")
        self.assertFalse((self.tmp / "escaped.txt").exists())

    def test_the_peoplesoft_pages_pack(self):
        r = hl.compile_pack(ROOT / "packs" / "peoplesoft-pia", self.tmp / "pia.lore.db", log=lambda *_: None)
        self.assertEqual(r["checked"]["fail"] + r["checked"]["error"], 0)  # pass with Playwright, else unchecked
        self.assertEqual(r["examples"], 8)
        lo = hl.Lore(self.tmp / "pia.lore.db")
        self.assertIn("[id='#ICSave']", hl.cmd_symbol(lo, type("A", (), {"name": "#ICSave"})))
        files = [f["path"] for f in hl.lore_files(lo.meta)]
        self.assertIn("run_snippet.py", files)
        self.assertIn("fixture/content.html", files)



class LivingTest(unittest.TestCase):
    """A living lore: written as agents learn, updated in place with a history, aliases, quiet recall, merge."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.lv = hl.Living(self.tmp / "field.lore.db")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_a_topic_written_again_is_updated_and_the_old_one_kept(self):
        self.assertEqual(self.lv.remember("Repo/Mono Repo/Build", "Bazel; CI runs the full suite.", "bodkin"), "added")
        self.assertEqual(self.lv.remember("repo/mono-repo/build", "Bazel 7; CI runs the full suite.", "dabkin"),
                         "updated")
        self.assertEqual(self.lv.remember("repo/mono-repo/build", "Bazel 7; CI runs the full suite."), "unchanged")
        self.assertEqual(self.lv.get("repo/mono-repo/build")["by"], "dabkin")
        self.assertEqual([h["body"] for h in self.lv.history("repo/mono-repo/build")], ["Bazel; CI runs the full suite."])
        self.assertTrue(self.lv.forget("repo/mono-repo/build", "frank", "wrong repo"))
        self.assertIsNone(self.lv.get("repo/mono-repo/build"))
        self.assertEqual(len(self.lv.history("repo/mono-repo/build")), 2)
        self.assertEqual(self.lv.search("bazel"), [])

    def test_one_fact_one_home(self):
        fact = "Orders are never deleted, only archived, because finance must keep every record for seven years."
        self.assertEqual(self.lv.remember("repo/shop/orders", fact), "added")
        with self.assertRaises(hl.SameFact) as e:              # the same fact, said again under another topic
            self.lv.remember("repo/shop/gotchas", "Note: orders are never deleted, only archived, as finance must keep "
                                                  "every record for seven years.")
        self.assertIn("repo/shop/orders", str(e.exception))
        self.assertIsNone(self.lv.get("repo/shop/gotchas"))
        self.assertEqual(self.lv.remember("repo/shop/gotchas", "Tests need a local Postgres on port 5433, or most of "
                                                               "them skip without a word."), "added")
        self.assertEqual(self.lv.remember("repo/shop/orders", fact + " Audits ask for them."), "updated")   # its own home
        self.assertEqual(self.lv.remember("repo/shop/notes", fact, overlap_ok=True), "added")

    def test_secrets_never_get_in(self):
        self.lv.remember("env/prod", "Deploys use token=hunter2xyz and key AKIAABCDEFGHIJKLMNOP via https://u:pw@h/x"
                                     " with db_password=dbpw42")
        body = self.lv.get("env/prod")["body"]
        for secret in ("hunter2xyz", "AKIAABCDEFGHIJKLMNOP", "u:pw@", "dbpw42"):
            self.assertNotIn(secret, body)

    def test_aliases_join_names(self):
        self.lv.remember("people/frank/preferences", "Frank wants minimal testing; CI catches regressions.")
        self.lv.alias("flynam", "frank")
        self.lv.alias("Linium F", "frank")
        self.assertEqual(self.lv.names_of("flynam"), ["frank", "flynam", "linium f"])
        self.assertEqual([h["topic"] for h in self.lv.search("flynam")], ["people/frank/preferences"])
        self.assertEqual([h["topic"] for h in self.lv.search("linium f")], ["people/frank/preferences"])

    def test_recall_is_quiet_unless_it_matters(self):
        self.lv.remember("repo/mono-repo/build", "Build with bazel; the full suite takes 20 minutes in CI.")
        self.lv.remember("people/frank/preferences", "Frank wants minimal testing.")
        self.lv.alias("linium f", "frank")
        self.assertEqual(self.lv.recall("yeah do it"), [])
        self.assertEqual(self.lv.recall("ok sounds good, go")[:1], [])
        self.assertEqual([r["topic"] for r in self.lv.recall("how do I build the mono repo?")],
                         ["repo/mono-repo/build"])
        self.assertEqual([r["topic"] for r in self.lv.recall("ask linium f how much testing he wants")],
                         ["people/frank/preferences"])
        self.assertEqual(self.lv.recall("how do I build the mono repo?", skip={"repo/mono-repo/build"}), [])

    def test_merge_another_machines_lore(self):
        other = hl.Living(self.tmp / "other.lore.db")
        self.lv.remember("env/prod", "Prod is us-gov-west-1.")
        other.remember("user/preferences", "Short answers.")
        other.alias("flynam", "frank")
        c = self.lv.merge(other.backup(self.tmp / "copy.lore.db"))
        self.assertEqual((c["added"], c["aliases"]), (1, 1))
        self.assertEqual({t["topic"] for t in self.lv.topics()}, {"env/prod", "user/preferences"})

    def test_the_command_line(self):
        db = str(self.tmp / "cli.lore.db")
        self.assertEqual(run("living", db, "remember", "env/ci", "GitHub", "Actions", "on", "push")[0], 0)
        code, out = run("living", db, "search", "actions")
        self.assertEqual(code, 0)
        self.assertIn("env/ci", out)

if __name__ == "__main__":
    unittest.main()

"""The event log (lorewell.Log), and the stores it shares a base with. No network, no model."""
import json
import os
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import lorewell  # noqa: E402


class LogTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "agent.log.db"
        self.log = lorewell.Log(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def fill(self):
        self.log.extend([
            {"kind": "user", "text": "Can you move the billing jobs to the new cluster?", "session": "s1", "agent": "ana",
             "at": "2026-11-02 09:00:00"},
            {"kind": "assistant", "text": "On it: the cron jobs first.", "session": "s1", "agent": "ana",
             "at": "2026-11-02 09:00:05"},
            {"kind": "tool_call", "who": "bash", "text": "kubectl apply -f billing-cron.yaml", "session": "s1", "agent": "ana",
             "at": "2026-11-02 09:01:00"},
            {"kind": "tool_result", "text": "cronjob.batch/billing-nightly created", "session": "s1", "agent": "ana",
             "at": "2026-11-02 09:01:02"},
            {"kind": "user", "text": "Which column holds the price after the migration?", "session": "s2", "agent": "ana",
             "at": "2026-11-20 14:00:00"},
            {"kind": "assistant", "text": "prc_v2, in items_g2: prc and prc_usd are the old ones.", "session": "s2",
             "agent": "ana", "at": "2026-11-20 14:00:09"},
        ])

    def test_append_search_read(self):
        self.fill()
        seq = self.log.append("note", "remember: the nightly billing job runs at 02:00", session="s3", agent="ana")
        self.assertEqual(seq, 7)
        hits = self.log.search("billing cron")
        self.assertTrue(hits and hits[0]["seq"] in (3, 4), hits)   # (a prefix: cron finds cronjob)
        self.assertIn("[", hits[0]["snippet"])                           # the match marked in the snippet
        self.assertEqual([h["seq"] for h in self.log.search("price migration column")], [5])
        self.assertEqual(self.log.search("nothing-like-this zzz"), [])
        self.assertTrue(self.log.search("billing zzznope"), "any word, when every word finds nothing")
        self.assertEqual({h["session"] for h in self.log.search("billing", session="s1")}, {"s1"})
        self.assertEqual({h["kind"] for h in self.log.search("billing", kinds=["tool_call"])}, {"tool_call"})
        self.assertEqual([h["seq"] for h in self.log.search("prc_v2", since="2026-11-15")], [6])
        rows = self.log.read(2, 4)
        self.assertEqual([r["seq"] for r in rows], [2, 3, 4])
        self.assertEqual(rows[1]["text"], "kubectl apply -f billing-cron.yaml")  # verbatim
        self.assertEqual([r["seq"] for r in self.log.around(3, before=1, after=1)], [2, 3, 4])
        self.assertEqual([r["seq"] for r in self.log.around(5, before=3, after=3)], [5, 6], "within its session")

    def test_secrets_never_get_in_and_big_events_are_clipped(self):
        self.log.append("tool_result", "export OPENAI_API_KEY=sk-abcdefghijklmnopqrstuvwxyz123456 done",
                        data={"env": "token=abc123secretvalue"})
        self.log.append("tool_result", "x" * (lorewell.LOG_EVENT_MAX + 50))
        raw = self.path.read_bytes()
        self.assertNotIn(b"sk-abcdefghijklmnopqrstuvwxyz123456", raw)
        self.assertNotIn(b"abc123secretvalue", raw)
        big = self.log.read(2, 2)[0]["text"]
        self.assertTrue(big.endswith("[... 50 more characters not kept]"))

    def test_append_only(self):
        self.fill()
        con = sqlite3.connect(self.path)
        with self.assertRaises(sqlite3.DatabaseError):
            con.execute("UPDATE events SET text = 'changed' WHERE seq = 1")
        with self.assertRaises(sqlite3.DatabaseError):
            con.execute("DELETE FROM events WHERE seq = 1")
        con.close()
        self.assertEqual(self.log.read(1, 1)[0]["text"], "Can you move the billing jobs to the new cluster?")

    def test_query_is_read_only_and_bounded(self):
        self.fill()
        cols, rows, more = self.log.query("SELECT kind, COUNT(*) AS n FROM events GROUP BY kind ORDER BY kind")
        self.assertEqual(cols, ["kind", "n"])
        self.assertIn(("tool_call", 1), rows)
        cols, rows, more = self.log.query("SELECT seq FROM events", n=4)
        self.assertEqual((len(rows), more), (4, True))
        for bad in ("INSERT INTO events (at, kind, text) VALUES ('x', 'x', 'x')", "DROP TABLE events",
                    "UPDATE events SET text = ''", f"ATTACH DATABASE '{self.tmp.name}/other.db' AS o",
                    "PRAGMA writable_schema = 1"):
            with self.assertRaises(lorewell.LoreError, msg=bad):
                self.log.query(bad)
        self.assertEqual(len(self.log.read(1, 100)), 6)

    def test_describe_and_sessions(self):
        self.assertEqual(self.log.describe(), {"events": 0})
        self.assertFalse(self.path.exists(), "reading doesn't create a log")
        self.fill()
        d = self.log.describe()
        self.assertEqual((d["events"], d["sessions"], d["first"], d["last"]), (6, 2, "2026-11-02 09:00:00", "2026-11-20 14:00:09"))
        self.assertIn(("user", 2), d["kinds"])
        s = self.log.sessions()
        self.assertEqual([x["session"] for x in s], ["s2", "s1"])            # latest first
        self.assertEqual((s[1]["from_seq"], s[1]["to_seq"], s[1]["events"]), (1, 4, 4))
        self.assertTrue(s[1]["opening"].startswith("Can you move the billing jobs"))
        self.assertEqual(self.log.query("SELECT session, events FROM sessions ORDER BY session")[1], [("s1", 4), ("s2", 2)])

    def test_import_messages(self):
        conv = Path(self.tmp.name) / "context-20261201-101500.jsonl"
        lines = [{"role": "system", "content": "you are an agent"},
                 {"role": "user", "content": [{"type": "text", "text": "how big is the disk?"}]},
                 {"role": "assistant", "content": [{"type": "text", "text": "Checking."},
                                                   {"type": "tool_use", "id": "t1", "name": "bash", "input": {"command": "df -h /"}}]},
                 {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "/dev/sda1 100G 42G"}]},
                 {"role": "assistant", "content": "42 of 100 GB used."}]
        conv.write_text("".join(json.dumps(x) + "\n" for x in lines))
        self.assertEqual(self.log.import_messages(conv, agent="bo"), 5)
        rows = self.log.read(1, 10)
        self.assertEqual([(r["kind"], r["who"]) for r in rows], [("user", None), ("assistant", None), ("tool_call", "bash"),
                                                                ("tool_result", None), ("assistant", None)])
        self.assertEqual(rows[2]["text"], "df -h /")
        self.assertEqual(json.loads(rows[3]["data"])["id"], "t1")
        self.assertEqual({r["session"] for r in rows}, {"context-20261201-101500"})
        self.assertEqual(self.log.search("disk")[0]["agent"], "bo")

    def test_stores_are_their_owners_only(self):
        self.log.append("note", "x")
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)

    def test_cli(self):
        self.fill()
        run = lambda *a: subprocess.run([sys.executable, str(HERE.parent / "lorewell.py"), "log", str(self.path), *a],
                                        capture_output=True, text=True, timeout=60)
        r = run("search", "price", "column")
        self.assertIn("#5 2026-11-20 14:00:00 [s2] user: Which [column] holds the [price]", r.stdout, r.stderr)
        r = run("read", "3", "--around")
        self.assertIn("#3", r.stdout)
        self.assertIn("tool_call bash: kubectl apply", r.stdout)
        r = run("query", "SELECT session, events FROM sessions ORDER BY session")
        self.assertEqual(r.stdout.splitlines()[:3], ["session | events", "s1 | 4", "s2 | 2"])
        r = run("query", "DELETE FROM events")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("read-only SQL", r.stderr)
        r = run("describe")
        self.assertIn("6 events in 2 sessions", r.stdout)
        r = run("sessions")
        self.assertTrue(r.stdout.startswith("s2 (ana)"), r.stdout)
        r = subprocess.run([sys.executable, str(HERE.parent / "lorewell.py"), "log", str(self.path), "append", "note", "-",
                            "--session", "s9"], input="from stdin\n", capture_output=True, text=True, timeout=60)
        self.assertEqual(r.stdout.strip(), "#7")


class SourcesTest(unittest.TestCase):
    """A log reading by itself: hobkin's out logs and Claude Code's transcripts, synced as it's searched."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.log = lorewell.Log(self.root / "history.log.db")

    def tearDown(self):
        self.tmp.cleanup()

    def hobkin(self):
        ana = self.root / "hob" / "ana"
        (ana / "archive").mkdir(parents=True)
        (self.root / "hob" / "_shared").mkdir()
        old = ("2026-12-01 09:00:00 frank> move the billing jobs to the new cluster\n"
               "2026-12-01 09:00:04 agent> On it!\n"
               "2026-12-01 09:00:05 $> kubectl apply -f billing-cron.yaml\n"
               "2026-12-01 09:00:07 => (exit code 0; now in ~/ops)\n    cronjob.batch/billing-nightly created\n"
               "2026-12-01 09:00:09 read_file> deploy/README.md\n")
        (ana / "archive" / "out-20261201-090010.log").write_text(old)
        (ana / "out").write_text("2026-12-02 10:00:00 frank> and the token is password=hunter2hunter2\n")
        return ana

    def test_hobkin_out_logs(self):
        ana = self.hobkin()
        self.log.add_source("hobkin", self.root / "hob")
        rows = self.log.read(1, 100)
        self.assertEqual([(r["kind"], r["who"]) for r in rows], [("user", "frank"), ("assistant", None), ("tool_call", "bash"),
                                                                ("tool_result", None), ("tool_call", "read_file"), ("user", "frank")])
        self.assertEqual(rows[3]["text"], "(exit code 0; now in ~/ops)\ncronjob.batch/billing-nightly created")
        self.assertEqual(rows[0]["session"], "ana 2026-12-01 09:00:00")
        self.assertEqual(rows[0]["agent"], "ana")
        self.assertNotIn("hunter2hunter2", rows[5]["text"])
        with open(ana / "out", "a") as f:                       # it goes on: only what's new is read
            f.write("2026-12-02 10:00:05 agent> thanks!\n")
        self.assertEqual(self.log.sync(), 1)
        self.assertEqual(self.log.sync(), 0)
        # compaction: the live log is archived (the same entries again: stored once) and starts afresh
        (ana / "archive" / "out-20261202-100010.log").write_text((ana / "out").read_text())
        (ana / "out").write_text("2026-12-02 11:00:00 frank> next thing\n")
        self.assertEqual(self.log.sync(), 1)
        self.assertEqual(self.log.describe()["events"], 8)

    def claude(self):
        proj = self.root / "cc" / "-home-me-repo"
        (proj / "s1" / "subagents").mkdir(parents=True)
        line = lambda **e: json.dumps({"sessionId": "11111111-2222-3333-4444-555555555555", "cwd": "/home/me/repo", **e}) + "\n"
        (proj / "11111111-2222-3333-4444-555555555555.jsonl").write_text(
            line(type="user", uuid="u1", timestamp="2026-12-03T09:00:00Z", message={"role": "user", "content": "why is the build red?"})
            + line(type="user", uuid="u2", isMeta=True, timestamp="2026-12-03T09:00:00Z",
                   message={"role": "user", "content": "<local-command-caveat>harness</local-command-caveat>"})
            + line(type="assistant", uuid="a1", timestamp="2026-12-03T09:00:05Z", message={"role": "assistant", "content": [
                {"type": "thinking", "thinking": "hmm"}, {"type": "text", "text": "Checking the CI log."},
                {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "gh run view --log-failed"}}]})
            + line(type="user", uuid="r1", timestamp="2026-12-03T09:00:09Z", message={"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "t1", "content": "test_parse FAILED: KeyError 'sku'"}]})
            + line(type="user", uuid="c1", isCompactSummary=True, timestamp="2026-12-03T10:00:00Z",
                   message={"role": "user", "content": "This session is being continued: the build was red because..."})
            + line(type="queue-operation", uuid="q1", timestamp="2026-12-03T10:00:00Z"))
        (proj / "s1" / "subagents" / "agent-x.jsonl").write_text(
            line(type="user", uuid="s1", agentId="abc123", isSidechain=True, timestamp="2026-12-03T09:30:00Z",
                 message={"role": "user", "content": "survey the parser"}))
        return proj

    def test_claude_code_transcripts(self):
        self.claude()
        self.log.add_source("claude-code", self.root / "cc")
        events = self.log.read(1, 100)
        rows = {r["text"][:20]: r for r in events}
        start = lambda t: next(r for r in events if r["text"].startswith(t))
        self.assertEqual(sorted(r["kind"] for r in rows.values()),
                         ["assistant", "summary", "tool_call", "tool_result", "user", "user"])
        self.assertNotIn("hmm", json.dumps(list(rows.values())), "thinking is left out")
        self.assertNotIn("<local-command-caveat>", json.dumps(list(rows.values())), "meta lines are left out")
        self.assertEqual(start("gh run view")["who"], "Bash")
        self.assertEqual(start("survey the parser")["session"], "11111111-2222-3333-4444-555555555555/abc123")
        self.assertEqual(json.loads(start("why is the build red")["data"])["project"], "-home-me-repo")
        self.assertEqual(self.log.sync(), 0, "a line seen again is stored once")
        hit = self.log.search("sku", session="11111111")              # a session by the start of its name
        self.assertEqual([h["kind"] for h in hit], ["tool_result"])

    def test_searches_of_the_log_leave_themselves_out(self):
        self.log.extend([
            {"kind": "user", "text": "deploy the widget service", "session": "s"},
            {"kind": "tool_call", "who": "Bash", "text": 'python3 "/x/lore.py" log "/x/h.db" search widget deploy',
             "session": "s", "data": {"id": "t9"}},
            {"kind": "tool_result", "text": "#1 [s] user: deploy the [widget] service", "session": "s", "data": {"id": "t9"}},
            {"kind": "tool_call", "who": "bash", "text": "lorewell log h.db search widget", "session": "h"},
            {"kind": "tool_result", "text": "#1 [s] user: deploy the [widget] service", "session": "h"}])
        self.assertEqual([h["seq"] for h in self.log.search("widget")], [1])
        self.assertEqual(len(self.log.search("widget", everything=True)), 5)

    def test_relative_times_and_valid_json(self):
        self.assertEqual(lorewell.when_from("2026-12-01"), "2026-12-01")
        self.assertTrue(lorewell.when_from("2d") < time.strftime("%Y-%m-%d %H:%M:%S"))
        seq = self.log.append("tool_call", "x", data={"token": {"nested": "sk-abcdefghijklmnopqrstuvwx"}, "ok": [1, 2]})
        data = json.loads(self.log.read(seq, seq)[0]["data"])         # still JSON, the secret out
        self.assertEqual(data["ok"], [1, 2])
        self.assertNotIn("sk-abcdefghijklmnopqrstuvwx", json.dumps(data))

    def test_history_skill(self):
        self.log.append("user", "x")
        r = subprocess.run([sys.executable, str(HERE.parent / "lorewell.py"), "log", str(self.log.path), "skill",
                            "--to", str(self.root / "skills")], capture_output=True, text=True, timeout=60)
        skill = (self.root / "skills" / "history" / "SKILL.md").read_text()
        self.assertIn("installed the history skill", r.stdout, r.stderr)
        self.assertTrue(skill.startswith("---\nname: history\ndescription: \""))
        self.assertIn(str(self.log.path.resolve()), skill)
        self.assertTrue((self.root / "skills" / "history" / "lore.py").exists())


class FindingTest(unittest.TestCase):
    """What came of using a log on a real history: questions in plain words, talk first, recent, files back."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.log = lorewell.Log(Path(self.tmp.name) / "h.log.db")

    def tearDown(self):
        self.tmp.cleanup()

    def test_plain_questions_and_talk_first(self):
        self.log.extend([
            {"kind": "tool_call", "who": "Bash", "text": "grep -rn 'free model' lookout/config.json lookout/notes.md"},
            {"kind": "user", "text": "use the free model for the lookout, it's only reviewing"},
            {"kind": "tool_result", "text": "lookout: free model, the free tier, free free free"}])
        hits = self.log.search("why did we give the lookout the free model")
        self.assertEqual(hits[0]["seq"], 2, hits)                    # filler words out; what was said first

    def test_filters_and_recent(self):
        self.log.extend([{"kind": "user", "text": "deploy it", "agent": "ana"}, {"kind": "user", "text": "deploy it too", "agent": "bo"},
                         {"kind": "tool_call", "who": "Write", "text": "{}", "agent": "ana"},
                         {"kind": "assistant", "text": "deployed", "agent": "ana"}])
        self.assertEqual([h["seq"] for h in self.log.search("deploy", agent="bo")], [2])
        self.assertEqual([e["seq"] for e in self.log.recent(2)], [2, 4])           # said, not done; oldest first
        self.assertEqual([e["seq"] for e in self.log.recent(5, agent="ana")], [1, 4])

    def test_a_file_back(self):
        w = lambda **i: {"kind": "tool_call", "who": "Write", "text": json.dumps(i), "data": {"input": i}}
        e = lambda **i: {"kind": "tool_call", "who": "Edit", "text": json.dumps(i), "data": {"input": i}}
        self.log.extend([
            w(file_path="/w/old/run.py", content="print(0)\n"),
            w(file_path="/w/tools/run.py", content="x = 1\nprint(x)\n"),
            e(file_path="/w/tools/run.py", old_string="x = 1", new_string="x = 2"),
            {"kind": "tool_call", "who": "Bash", "text": "sed -i s/print/log/ /w/tools/run.py"},
            e(file_path="/w/tools/run.py", old_string="print(x)", new_string="print(x * 2)"),
            {"kind": "tool_call", "who": "Bash", "text": "cd /w/scratch && cat > quick.sh <<'EOF'\necho hi\nEOF\nbash quick.sh"},
            {"kind": "tool_call", "who": "Bash", "text": 'python3 lore.py log h.db file run.py'}])
        f = self.log.file("tools/run.py")
        self.assertEqual((f["text"], f["written"], f["edits"], f["unreplayed"]), ("x = 2\nprint(x * 2)\n", 2, [3, 5], [4]))
        self.assertEqual(self.log.file("scratch/quick.sh")["text"], "echo hi\n")       # a heredoc, written as quick.sh
        self.log.append("tool_call", "", who="Edit", data={"input": {"file_path": "/w/tools/run.py", "old_string": "nope",
                                                                     "new_string": "x"}})
        self.assertEqual(self.log.file("tools/run.py")["stopped"], 8)
        self.assertIsNone(self.log.file("never.py"))

    def test_hobkin_history_sets_itself_up(self):
        home = Path(self.tmp.name) / "hobkins"
        (home / "ana").mkdir(parents=True)
        (home / "ana" / "out").write_text("2026-12-06 09:00:00 frank> remember the blue binder\n")
        log = lorewell.hobkin_history(home)
        skill = home / "_shared" / "skills" / "history" / "SKILL.md"
        self.assertTrue(skill.exists() and str(log.path.resolve()) in skill.read_text())
        self.assertEqual(log.sources(), [("hobkin", str(home.resolve()))])
        stamp = skill.stat().st_mtime_ns
        lorewell.hobkin_history(home)                                   # again: nothing changes
        self.assertEqual((log.sources(), skill.stat().st_mtime_ns), ([("hobkin", str(home.resolve()))], stamp))
        self.assertEqual(log.search("blue binder")[0]["who"], "frank")
        skill.write_text("an older version's")
        lorewell.hobkin_history(home)                                   # an upgraded lorewell: the skill follows
        self.assertIn("name: history", skill.read_text())

    def test_what_may_be_deleted_and_a_busy_log(self):
        home = Path(self.tmp.name) / "hobkins"
        (home / "ana" / "archive").mkdir(parents=True)
        old = home / "ana" / "archive" / "out-20261001-090000.log"
        old.write_text("2026-10-01 09:00:00 frank> the blue binder\n")
        log = lorewell.hobkin_history(home)
        self.assertFalse(log.has_read(old), "not read yet: not to be deleted")
        log.sync()
        self.assertTrue(log.has_read(old))
        with open(old, "a") as f:
            f.write("2026-10-01 09:01:00 frank> and the red one\n")
        self.assertFalse(log.has_read(old), "grown since: the new part isn't read")
        held = sqlite3.connect(log.path)
        held.execute("BEGIN EXCLUSIVE")                                # another hobkin syncing, say
        try:
            t0 = time.time()
            self.assertEqual(log.sync(wait=0.5), 0)
            self.assertLess(time.time() - t0, 5, "a busy log isn't waited on for long")
        finally:
            held.rollback()
            held.close()
        self.assertEqual(log.sync(), 1)

    def test_a_log_it_cant_write_is_still_searched(self):
        home = Path(self.tmp.name) / "hobkins"
        (home / "ana").mkdir(parents=True)
        (home / "ana" / "out").write_text("2026-12-06 09:00:00 frank> the green door\n")
        log = lorewell.hobkin_history(home)
        log.sync()
        with open(home / "ana" / "out", "a") as f:
            f.write("2026-12-06 09:01:00 frank> the red door\n")
        os.chmod(log.path, 0o400)                                        # as an agent sandboxed to its workspace sees it
        try:
            self.assertEqual(log.search("green door")[0]["seq"], 1)
        finally:
            os.chmod(log.path, 0o600)


class StoresTest(unittest.TestCase):
    """Notes, living lores and logs share one base: a schema made once, created when written, owner-only, redacted."""

    def test_one_base(self):
        for cls in (lorewell.Notes, lorewell.Living, lorewell.Log):
            self.assertTrue(issubclass(cls, lorewell.Store), cls)

    def test_notes_are_redacted_now_too(self):
        with tempfile.TemporaryDirectory() as tmp:
            notes = lorewell.Notes(Path(tmp) / "x.notes.db")
            self.assertEqual(notes.all(), [])
            self.assertFalse(notes.path.exists(), "reading notes doesn't create the file")
            notes.add("the deploy key is password=hunter2hunter2 for now", "deploy", "ana")
            self.assertNotIn("hunter2hunter2", notes.all()[0][4])
            self.assertEqual(stat.S_IMODE(os.stat(notes.path).st_mode), 0o600)


if __name__ == "__main__":
    unittest.main()

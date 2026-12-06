"""The event log (lorewell.Log), and the stores it shares a base with. No network, no model."""
import json
import os
import sqlite3
import stat
import subprocess
import sys
import tempfile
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

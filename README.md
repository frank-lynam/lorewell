# lorewell

Reference packs ("lores") for programming languages and their tools, that an AI agent looks things up in
instead of holding them in context. A whole language reference, every function, class and keyword, worked
examples, and the documentation of its command-line tools: far more than fits in a context window, searchable
in a few hundred tokens a lookup.

A lore is one SQLite file. Installed, it's a standard skill folder that any agent which reads skills can use.
It's designed for [hobkin](https://github.com/frank-lynam/hobkin), and
[Claude Code](https://code.claude.com) reads it as it is. Other tools reach it as an MCP server (below):

```text
jq-lore/
  SKILL.md       when to use it, and how (name and description in front matter)
  lore.py        the lookup tool: one stdlib-only Python file
  jq.lore.db     the lore
  jq.notes.db    what agents learned using it (made on the first note; kept across reinstalls)
```

One file, standard library only, Python 3.9+. No services, no embeddings, no network at lookup time.

**Setting it up at a site?** Follow [docs/RUNBOOK.md](docs/RUNBOOK.md): a step-by-step procedure (for a person
or an agent) from documentation and command-line tools to installed skills and a working workspace.

## Use a lore

```sh
pip install lorewell
lorewell compile packs/jq                  # a pack source (below) into jq.lore.db
lorewell install jq.lore.db                # for the agent that's here: hobkin's shared skills, else Claude Code's
lorewell install jq.lore.db --hobkin       # for every hobkin (~/.hobkins/_shared/skills/)
lorewell install jq.lore.db --claude       # for Claude Code (~/.claude/skills/)
lorewell install jq.lore.db --project .    # for one project's Claude Code (.claude/skills/)
lorewell install jq.lore.db --to DIR       # any skills folder
```

For VS Code's Copilot, Cursor or Claude Desktop, see [MCP](#in-vs-code-cursor-claude-desktop-and-other-mcp-clients) below.

The agent sees the skill's one-line description in its list of skills and opens it when a task touches the
language. From then on it looks things up:

```text
$ python3 jq-lore/lore.py symbol map
map  (function)
  map(f)
Runs f on every element of an array and collects the results: same as `[.[] | f]`.
On an object it maps the values and returns an array; use `map_values` to keep an object.
see: map_values, select
examples: map-select (Keep some elements), group-count (Count per group)  ->  examples --symbol map
```

| Command | What it gives |
| --- | --- |
| `info` | What the lore covers, its counts, where it came from |
| `cheatsheet` | The short page an agent reads once per task |
| `toc [ID]` | The outline, or one branch of it |
| `search WORDS [--kind K]` | Ranked hits with snippets (sections, symbols, tools, examples, notes); a word that's exactly a symbol's name puts that symbol first |
| `symbol NAME` | One function, class, keyword, operator...: signature, behaviour, see-also, examples, notes; a near miss suggests the right name |
| `show ID [--from N]` | A section, 80 lines at a time |
| `examples [WORDS] [--symbol NAME] [--id ID]` | Worked examples, each marked whether the language's own tool ran it as shown |
| `tools`, `tool NAME` | The language's command-line tools: purpose, usage, flags, real runs |
| `note TEXT [--on NAME]` | Keep something learned the hard way; it shows on that entry and in search from then on |
| `notes [WORDS]` | What's been noted |

Every output is short and paged: a lookup can't flood an agent's context. Outside a skill folder, point it at a
lore with `--lore FILE` or `LORE=FILE`.

## In VS Code, Cursor, Claude Desktop and other MCP clients

Claude Code (in the terminal or in VS Code) and hobkin use the skill folder directly. For any other AI tool
that speaks [MCP](https://modelcontextprotocol.io), a lore is also an MCP server over stdio: the same lookups
as tools (`cheatsheet`, `search`, `symbol`, `toc`, `show`, `examples`, `tools`, `tool`, `note`, `info`). An
installed skill's own `lore.py` serves it, so the editor needs nothing installed:

```sh
python3 ~/.claude/skills/jq-lore/lore.py mcp          # its own lore
lorewell mcp jq.lore.db peoplecode.lore.db          # several: each tool then takes `lore`
```

VS Code (`.vscode/mcp.json` in a workspace, or **MCP: Open User Configuration**):

```json
{
  "servers": {
    "jq-lore": {"type": "stdio", "command": "python3", "args": ["/home/you/.claude/skills/jq-lore/lore.py", "mcp"]}
  }
}
```

Cursor (`.cursor/mcp.json`) and Claude Desktop (`claude_desktop_config.json`) take the same command under
`mcpServers`:

```json
{
  "mcpServers": {
    "jq-lore": {"command": "python3", "args": ["/home/you/.claude/skills/jq-lore/lore.py", "mcp"]}
  }
}
```

The server tells the model how to use it (read the cheatsheet once, look up what it isn't sure of), and stdout
carries nothing but the protocol. Notes an agent makes through MCP land in the same notes file as everyone
else's.

## Make a lore: the pack source

A lore is compiled from a pack source: a folder of plain files you can read, review and keep in git.
[`packs/jq`](packs/jq) is a small hand-written one.

| File | What it holds |
| --- | --- |
| `pack.json` | `name` (it names the skill: `NAME-lore`), `title`, `description`, `language`, `version`, `sources` (where it came from), `check` (below) |
| `sections.jsonl` | The reference's text, one section per line: `id`, `parent`, `title`, `body` (Markdown), `source` |
| `symbols.jsonl` | One per function, class, keyword...: `name`, `kind` (function, method, class, property, event, keyword, operator, statement, type, variable, constant, directive, builtin, other), `signature`, `summary`, `body`, `section`, `source`, `see` |
| `examples.jsonl` | `id`, `title`, `code`, `input` (stdin), `expect` (its output), `notes`, `symbols` (which it shows) |
| `tools.jsonl` | One per command-line tool: `name`, `purpose`, `usage`, `body`, `flags` (`flag`, `meaning`), `runs` (`command`, `output`) |
| `cheatsheet.md` | The essentials: a screenful at most |
| `skill.md` | How to work in this language (testing, conventions), added to the skill's instructions |
| `files/` | Helper files that ship with the lore (a check harness, test fixtures, small scripts for its tools): stored inside the `.lore.db`, written to the skill folder's `files/` on install, listed in its `SKILL.md` |

`source` on every section and symbol says where in the original documentation it came from, so a reviewer can
check it.

**Packs that come with it:** [`packs/jq`](packs/jq), a small sample (a language and its tool), and
[`packs/peoplesoft-pia`](packs/peoplesoft-pia): testing PeopleSoft pages (PIA) with Playwright for Python. That
one is a hand-written starter from general PeopleSoft knowledge (the TargetContent frame, `/psp/` and `/psc/`
URLs, `RECORD_FIELD$row` ids, waiting out server round trips, toolbar and message-box ids that start with `#`),
whose examples run against a small imitation of PIA's structure in its `files/` (they pass where Playwright and
Chromium are installed, and are unchecked elsewhere). Ids and behaviour vary by PeopleTools version: verify on
your pages, note what differs, and extend it with your team's own test scripts (`lorewell build` into the same
folder keeps everything written by hand).

**Checked examples.** With `check` in `pack.json`, `compile` runs every example through the language's own
tool and records whether it ran as shown: `{"command": "jq -c -f {file}", "ext": ".jq"}` writes the example's
code to `{file}`, feeds its `input` on stdin, and compares the output with `expect`. A failing example fails the
compile (exit 1) and is marked as failed in the lore, so an agent knows not to trust it. `--no-check` skips
this, for instance where the tool isn't installed.

**A harness for checks.** When examples need more than a command to run (a browser, a server, a fixture), put
the harness in `files/` and point `check` at it with `{pack}`, the pack source folder: `{"command": "python3
{pack}/files/run_snippet.py {file}", "ext": ".py", "compare": "words", "timeout": 60}`. A harness that can't
run where it is (no browser installed, say) exits with code 77: the example is recorded as unchecked, not
failed, so a lore still compiles on a machine without it.

**One schema at a time.** A lore records its schema version, and `lore.py` refuses a lore of another version
with "rebuild it": lores are built artifacts, rebuilt from their source, never converted.

## Build a lore from any documentation

Hand-writing a pack is fine for a small language; a real one (PeopleCode, a vendor's DSL) has thousands of
pages. `lorewell build` has a model write the pack source from the documentation itself:

```sh
export LORE_API_KEY=...            # any OpenAI-format endpoint (OpenRouter, a gateway, Ollama, vLLM...),
                                   # or Anthropic-format with --api anthropic
lorewell build jq https://jqlang.org/manual/v1.7/ --tool jq --version 1.7 \
    --check 'jq -c -f {file}' --check-ext .jq --check-compare json \
    --base-url https://openrouter.ai/api/v1 --model nvidia/nemotron-3-ultra-550b-a55b
lorewell review packs/jq          # check what it made, in the browser
lorewell compile packs/jq         # then compile and install as usual
```

1. **Gather.** PDFs (with `pdftotext`), HTML (files, folders or URLs; navigation and scripts dropped,
   headings and code kept), Markdown and text, scripts that use the tools (`.sh`, `.dms`, `.sql`, `.ps1`,
   `.bat`, logs and captured terminal sessions: how a team really uses them), and for each `--tool`, its help
   and man page. Each becomes a numbered text source in `packs/NAME/.build/sources/`.

   **Tools nobody outside your network has seen.** `--tool` tries the help flags of every era (`--help`, `-h`,
   `-help`, `-H`, `-?`, `help`, `/?`), then has the model read that help and propose the help pages of its
   subcommands, two levels down (`--help-limit`, default 60 pages). Plain code runs a proposal only if it asks
   for help (subcommand words, then a help flag, or `help WORD`), so a build never lists, exports, connects or
   changes anything, whatever the model suggests. Tools always run with no stdin, so one waiting for a login
   just gets end-of-file.
2. **Chunk** at headings into pieces a model reads whole.
3. **Distill.** Each chunk goes to the model, which writes sections, symbols, examples and tools in its own
   words, each with a short quote from the passage it rests on (`--jobs` at a time).
4. **Verify,** in plain code: each quote is looked up in its chunk (whitespace, case, Markdown marks and a
   shortening "..." aside). Found, it becomes a citation (`manual, lines 1843-1844`); not found, the entry is
   flagged for review. Duplicates (a manual and its man page) are merged, and an example is tied only to the
   symbols its code really uses.
5. **Finish.** The model writes the description, the cheatsheet and the skill text from the merged entries.

Every model answer is saved in `.build/answers/` as it comes, keyed by the question alone (each one notes which
model answered it): a rebuild asks again only about what changed, and `--redo` asks everything again.

**A build that stops carries on.** Run the same command again and it picks up where it was, on the same model or
another, even at another API (`--base-url`, `--model`, `--api openai|anthropic`). URL sources are kept after the
first fetch (`--refetch` to fetch them again).

- **A flaky endpoint is waited out:** timeouts, dropped connections, 5xx, rate limits (as long as a `Retry-After`
  asks) and replies that aren't an answer (a gateway's HTML error page, an empty or broken body) are retried, for up
  to `--patience` minutes per question (default 10).
- **A refused key, no credits, a used-up quota, an unknown model,** or an endpoint still down when the patience
  runs out, stop the build: nothing new is asked, the questions already out finish and are saved, and it says to
  run it again.
- **A passage too long for the model's context** is asked again in halves.
- **A passage that fails on its own** (an answer that's never JSON, a request the API rejects) is listed in
  `.build/failed.json`, and the build stops before writing a pack with a hole in it; run it again to retry them, or
  `--allow-gaps` to build without them. What people did outlives a rebuild: entries written by hand, and entries accepted, edited or
rejected in review, stay as they are, and a hand-edited cheatsheet or skill text is kept. So a build can also
extend a hand-written pack. `--limit N` tries a build on the first
N chunks. With `--check`, `compile` runs the examples; `--check-compare json` compares their output as JSON
values (spacing aside), `words` ignoring spacing, `exact` (the default) as text.

For a sense of scale: built from jq's online manual and its man page, with Nemotron 3 Ultra, it made 236
sections, 178 symbols and 280 examples (252 of them run as documented) in 23 chunks, for under a dollar, with
48 entries flagged for review. `packs/jq` is the hand-written comparison: 40 symbols, 12 examples.

## Review

`lorewell review packs/NAME` serves a page on `127.0.0.1:8765` (local only, and changes need a token
embedded in the page). Each entry is shown beside the source lines it cites, its quote highlighted; flagged
and unreviewed entries come first. Accept, reject, or edit and save: the pack source's JSONL is updated in
place, and `compile` leaves rejected entries out. Examples can be run through the pack's check command, and
the cheatsheet and skill text edited, from the same page.

## Code that lives in a database: the workspace

Some languages keep their code in a database, not in files: PeopleCode, Oracle Forms and many vendor platforms
are edited through their own tools and saved straight into tables. When a lore's tools can list, pull and deploy
that code, the lore can carry **operations** too, and the same `lore.py` works the code from a git repo, so
developers (and Claude Code, in VS Code) work in files with history, review and branches, while the database
stays where the code runs.

**The operations** are in the pack source's `operations.json`: a command template for each thing the tools can
do, with `{placeholders}`.

```json
{"variables": {"db": "the database to work in"},
 "secrets": {"password": "the database password"},
 "layout": {"ext": {"PeopleCode": ".pcode", "SQL": ".sql", "*": ".txt"}},
 "operations": {
   "list":     {"command": "pscli list -db {db} -type {type}", "parse": "^(?P<type>\\S+) (?P<name>\\S+)$"},
   "pull":     {"command": "pscli export -db {db} -type {type} -name {name} -out {file}"},
   "deploy":   {"command": "pscli import -db {db} -type {type} -name {name} -in {file} -pw {password}"},
   "validate": {"command": "pscli validate -in {file}"}}}
```

Operations: `list` and `project_list` (output parsed line by line with `parse`), `pull`, `deploy`, `validate`,
`compile`, `build_project`, `export_project`. `build` drafts them from the tool documentation and scripts it
learned, flagged for review; the review page edits them (and refuses one that doesn't hold together); `compile`
checks them again. Every command is one program and its words, no shell: it's split into words before values
are filled in, so a value is always exactly one word.

**A workspace** is a repo set up for a lore with operations:

```sh
cd my-peoplesoft-repo
python3 ~/.claude/skills/pscli-lore/lore.py ws init    # config, .gitignore lines, VS Code tasks
# fill in .lore-workspace/config.json's variables (db...); export LORE_PASSWORD=... (secrets: env only)
lore.py ws test                                         # list, pull one object, validate it: nothing changes
lore.py ws pull --project HR_FIX                        # into src/TYPE/NAME.ext
lore.py ws status --remote                              # changed here, in the database, or both
lore.py ws validate src/PeopleCode/JOB.EMPLID.FieldChange.pcode
lore.py ws deploy src/PeopleCode/JOB.EMPLID.FieldChange.pcode --compile
```

- **A pull never loses work:** a file changed here since its last pull is left alone (`--force` to overwrite).
- **A deploy never overwrites someone else's:** it compares the database's copy with what you pulled first.
  If someone deployed over it since, it stops and saves the base, theirs and yours side by side, with the
  command to open a three-way merge in VS Code (`code --merge ...`). Merge by hand, then `deploy --force`.
- **Secrets** come only from environment variables (the config names them), and are masked in every message.
- **Site differences** go in the config's `operations`, which override the lore's without a rebuild.
- **The skill knows:** a lore with operations adds a section to its `SKILL.md` saying how to pull, validate and
  deploy, and to bring a conflict to a person rather than force it.

## A lore of your own code

`lorewell code ROOT` makes a lore of a code base itself, mechanically (no model, seconds), so an agent writing
code for it looks first at how this code already does it, and matches it. That matters most where the model
knows the language least: a team's PeopleCode, a house DSL.

```sh
lorewell code ~/src/app -o app-code.lore.db                          # Python (ast) and JavaScript built in
lorewell code ws/src --patterns peoplecode.json --name hr -o hr-code.lore.db   # any language: patterns are data
lorewell install hr-code.lore.db
```

- **Every definition** is a symbol: its signature, the comment or docstring above it, its body, where it is,
  and who refers to it. A file with no definitions (a database object: one per file) is a symbol itself,
  kind `object`, named by its file.
- **Its tests** become examples of what they run (`examples --symbol NAME`).
- **Idioms:** what the code calls but doesn't define (the language's built-ins, the platform's API), ranked by
  use, with three real examples each: `show idioms`, `examples --symbol SQLExec`. The team's way, counted.
- **History** per file: git when it's a repo, else a workspace's pull record, else `--history "CMD {path}"`.
- **Patterns** for other languages: `{".ext": [{"kind": "function", "re": "...(?P<name>\\w+)..."}]}`, one
  regex per kind of definition (see the [runbook](docs/RUNBOOK.md) for PeopleCode's).

## Living lores: what agents learn, kept as they go

A built lore is reference: read-only, rebuilt from its source. A **living lore** is the other kind: a file of
topics that agents (and people) write as they learn, and correct when they learn better. hobkin keeps one per
machine, its **field lore** (`~/.hobkins/_shared/field.lore.db`), for what its hobkins know about their people,
code bases, build systems and environments.

```
lorewell living FILE remember repo/monorepo/build "Bazel; CI runs the full suite on every push (about 20 min)."
lorewell living FILE search build suite      # ranked topics
lorewell living FILE topic repo/monorepo/build
lorewell living FILE topics repo/            # every topic, or those under a prefix
lorewell living FILE history repo/monorepo/build
lorewell living FILE forget repo/oldthing --why "the repo's gone"
lorewell living FILE alias flynam frank      # flynam means frank: looking up one finds the other
lorewell living FILE stale 90                # not checked in 90 days
lorewell living FILE merge OTHER_FILE        # another machine's: newest wins, nothing lost
```

- **Topics, not notes.** A topic is a name (`people/frank/preferences`, `repo/NAME/architecture`, `env/prod`) and
  what's known about it. Writing a topic again updates it; the version it replaces goes to the history, so nothing
  is lost and a bad edit is easy to undo.
- **One fact, one home.** A write that says what another topic already says (a sentence of eight or more words,
  most of them the same) is refused, naming that topic: update it there, or point to it. So a change is made
  once, not chased through ten copies. (`overlap_ok=True` in Python files it anyway.)
- **Secrets never get in.** Every write goes through a redaction floor (keys, tokens, passwords, credentials in URLs,
  long secret-looking blobs), whoever writes it.
- **Aliases** join names that mean the same one: a person's board name, login and full name. A search for any of
  them finds what's filed under the others.
- **Recall** (`Living.recall(text)`, what hobkin uses) is the quiet search: only topics that share at least two of a
  message's meaningful words come back, so chatter like "yeah do it" brings up nothing.
- From Python: `lorewell.Living(path)` with `remember`, `forget`, `get`, `topics`, `search`, `recall`, `history`,
  `alias`, `names_of`, `stale`, `backup` (a consistent copy, safe while others write) and `merge`.

## Logs: everything kept, found when it's wanted

A living lore holds what's been distilled; a **log** keeps what happened. Every event (a message, a tool call, its
output, anything an agent or its harness records) goes in as it was, and stays: nothing is summarised on the way in,
because a summary throws away exactly the detail a later question turns on. When the agent needs something, it
searches the log, reads the stretch it found word for word, or asks it in SQL. The better the model, the better
that works; and nothing has to guess at writing time what will matter later.

```
lorewell log FILE source add hobkin ~/.hobkins               # read every hobkin's out logs here, by itself
lorewell log FILE source add claude-code ~/.claude/projects  # and Claude Code's session transcripts
lorewell log FILE skill                     # the history skill, for the agent that's here (hobkin, Claude Code)
lorewell log FILE search billing cron --since 2d       # ranked events, with snippets (2d, 6h, or a date)
lorewell log FILE recent                    # the latest messages, word for word: where was I?
lorewell log FILE read 4182 --around        # what led up to event 4182 and what came of it, verbatim
lorewell log FILE file scratch/quick.py --out quick.py   # a file back: last written whole, then its edits
lorewell log FILE query "SELECT kind, COUNT(*) FROM events WHERE session LIKE 'b874%' GROUP BY kind"
lorewell log FILE describe                  # events, sessions, time span, kinds, agents, columns
lorewell log FILE sessions                  # latest first, each with how it opened
lorewell log FILE append user "move the billing jobs" --session s1   # or write events yourself
lorewell log FILE import conversation.jsonl                          # or bring in a conversation file
```

**It reads by itself.** Give a log its sources and it keeps up with them: every search (and read, query,
sessions) first reads what's new in each, from where it stopped last time (a stat a file when nothing's changed;
a file cut back or replaced is read again from the top, and what it already has is stored once). Nothing about the
agents changes: hobkin keeps writing its out logs and Claude Code its transcripts, as they always have.

- **hobkin:** each agent's `out` log and the copies compaction keeps in `archive/`: what people said, what the agent
  said, each command and what it printed (hobkin keeps the first 1,000 and last 800 characters of a long output
  there), and its notices. One out log is one session, the same name live and archived.
- **Claude Code:** every session's transcript, each message in full, with its time; a subagent's work is a session of
  its own (`SESSION/AGENT`), a compaction's summary is kind `summary` (not someone's words), a notification
  `system`, and the harness's own bookkeeping lines are left out. Thinking isn't kept.
- **With hobkin, there's nothing to do.** Install lorewell beside it (`pip install "hobkin[lore]"`) and each hobkin,
  as it starts, calls `lorewell.hobkin_history(HOME)`: the log (`_shared/history.log.db`) reading every hobkin's
  out logs, brownies' too, and the history skill in `_shared/skills`, which every hobkin there is offered. It's
  caught up in the background, and before hobkin deletes an old archive it reads it in, so nothing goes unread
  (no cron). A hobkin in safe mode can't write the log, so its searches read it as it stands.
- **The history skill** (`log FILE skill`) is a standard skill folder with this log's path written in: any
  skill-reading agent searches its past with it, no change to the agent.

**Made for searching, by searching it.** These came of using a log on a real history:
- **Questions in plain words:** a question's filler words ("why did the") are left out of the search, and what people
  said outranks what tools printed when they match about as well (a long command matches many words by its size).
- **Searches leave themselves out:** searching the log is itself logged, and left in every search would find the ones
  before it. Calls to the log and what they printed are left out (`--all` puts them back).
- **`recent`:** after a compaction, or a break, the latest messages as they were said.
- **`file PATH`:** a file as it last was, rebuilt from the log: the last time it was written whole (an agent's write
  tool, or a heredoc), then each edit since, in order. For a scratch file that's gone. It says so when an edit no
  longer fits, and when later commands touched the file some other way (a script, sed) that can't be replayed.
- **Filters:** `--session` (the start of a name), `--kind`, `--agent`, `--who` (a tool or a person), `--since 2d`.
- Session ids show as their first 8 characters; `read` keeps an event's lines (code reads as code), `search` a line a
  hit.

- **Append-only, for real.** Events can't be changed or taken out: the database refuses (triggers), whoever asks.
  Each event has a `seq`, a time, its session and agent, its `kind` and `who`, its `text` and any JSON `data`.
- **Indexed as it's written.** Full-text search is kept in step by the write itself, so there's no indexing job to
  run. The `sessions` view (each session's span, size and opening message) is SQL, worked out when it's asked for.
- **SQL, read-only.** `query` opens the log read-only and refuses anything but reading (no writes, no `ATTACH`, no
  `PRAGMA`), and returns at most `-n` rows. Every other command is bounded too.
- **Secrets never get in.** Every event goes through the same redaction floor as notes and living lores (an event's
  JSON data string by string, so it stays valid JSON); an event's text is kept up to 200,000 characters (a command
  that printed more keeps its start).
- **Only its owner reads it** (mode 600), like every file lorewell writes for agents.
- **Distilled facts can point back.** A living lore topic's `--source` can name where it came from (`log FILE#4182`),
  so a fact that looks stale can be checked against what was actually said.
- From Python: `lorewell.Log(path)` with `append`, `extend`, `import_messages`, `add_source`, `sync`, `search`, `recent`,
  `read`, `around`, `file`, `query`, `describe` and `sessions`; `lorewell.hobkin_history(home)` sets a hobkin home up.

Notes, living lores and logs are the three kinds of file agents keep, and they share one base (`Store`): created
when first written, its schema made once, owner-only, every write redacted.

## Tests

```sh
python3 -m unittest discover -v tests
```

## Releasing

Releases go to PyPI from GitHub Actions with Trusted Publishing (no token stored), the same way as hobkin:
bump `__version__` in `lorewell.py` (calendar versions: `YYYY.M.D`, then `.1`, `.2` for more that day), commit
and push, then publish a GitHub release tagged `vYYYY.M.D` to match.
The workflow tests on Python 3.9, 3.12 and 3.14, checks the tag, builds and uploads. Running it by hand
(Actions → Publish → Run workflow) goes to TestPyPI instead.

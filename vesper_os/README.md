# VESPER OS — a voice-first, modular AI operating system

VESPER OS turns the existing VESPER assistant (`vesper.py`) from a
*one-tool-per-utterance* voice assistant into an **orchestrator that selects and
chains many tools per spoken command** across ~30 services — Google Workspace,
Meta, productivity apps, developer tools and the web — behind a modular MCP-style
plugin framework.

It is **additive**: it imports and reuses the tuned engines already in
`vesper.py` (Gemini, Kokoro TTS, ChromaDB memory, the Selenium WhatsApp/Instagram
agents) and never rewrites them. Both the old assistant and VESPER OS remain
runnable.

```
"Find the latest AI news, summarize it, create a Google Doc,
 share it with my team on Slack and send me the link on WhatsApp."

  web.search → web.scrape → llm.summarize → google.docs.create
             → slack.post → meta.whatsapp.send

VESPER selects, executes and chains all six tools, passing the doc link
between steps, then speaks one summary back.
```

---

## Quick start

```bash
# 1. Install (framework core needs only the stdlib; connectors pull their libs)
pip install -r vesper_os/requirements.txt

# 2. Configure what you use
cp vesper_os/config/.env.example .env      # fill in the keys you have

# 3. Try it WITHOUT any keys — dry-run prints the plan + spoken summary
python -m vesper_os --text "find the latest AI news and summarise it" --dry-run

# 4. Inspect routing / health
python -m vesper_os --list-tools
python -m vesper_os --health

# 5. Run the voice-first loop (falls back to console input without a mic)
python -m vesper_os
```

> `--no-monolith` runs VESPER OS standalone with lightweight fallbacks (a direct
> Gemini client, print-TTS, in-memory store) — handy for CI and machines without
> the heavy audio/vision stack.

---

## Architecture

```
voice / text
     │
     ▼
 SemanticLayer   normalize synonyms, Hindi/Hinglish verbs, intent families
     │
     ▼
   Planner   semantic-shortlist tools → Gemini → JSON multi-step Plan (a DAG)
     │            (saved-workflow shortcut · user-preference injection)
     ▼
 PlanExecutor   topo-sort · ${stepN.field} substitution · retries · spoken reply
     │
     ▼
  MCPManager   discover / load / unload / execute   ── ToolRegistry (semantic index)
     │                                                       ▲
     ├── in-process Connectors (connectors/<name>/)          │ register
     └── external MCP servers (stdio JSON-RPC)  ─────────────┘
```

| Layer | File | Role |
|-------|------|------|
| Contracts | `core/connector.py`, `core/manifest.py`, `core/types.py` | `ToolSpec`/`ToolResult`/`Connector`, manifests, `Plan`/`PlanStep` |
| Registry | `core/registry.py` | unified tool catalog + embedding-based semantic routing |
| Manager | `core/manager.py`, `core/mcp_client.py` | dynamic register/load/unload/execute; mount external MCP servers |
| Planning | `core/planner.py`, `core/executor.py` | NL → multi-step plan → chained execution |
| Intent | `core/semantic.py` | synonyms, paraphrase, multilingual normalization |
| Memory | `core/context.py` | preferences + saved/recurring workflows (reuses `MemoryModule`) |
| Bridge | `bridge/legacy.py` | imports `vesper.py` engines; degrades to fallbacks |
| App | `app.py`, `__main__.py` | orchestrator + voice loop + CLI |

### How a command becomes chained actions
1. **Normalize** the utterance (`SemanticLayer`) — "mujhe kal yaad dilana" and
   "don't let me forget tomorrow" converge.
2. **Shortlist** the most relevant tools by embedding similarity (`ToolRegistry`),
   because native function-calling degrades past a few dozen tools and the full
   system has 100+.
3. **Plan** — Gemini returns strict JSON: a list of steps, each
   `{tool, args, depends_on, output_var}`. Args reference earlier outputs with
   `${stepN.field}` (e.g. `${step4.doc_link}`).
4. **Execute** — `PlanExecutor` topo-sorts, substitutes references, retries on
   failure per the step's `on_error`, and renders the `speak_template`.

---

## Connectors

| Status | Connector | Tools (examples) | Auth |
|--------|-----------|------------------|------|
| ✅ full | `llm` | answer, summarize, transform | none |
| ✅ full | `filesystem` | read, write, list, search, move, delete | none (sandboxed) |
| ✅ full | `terminal` | run (allowlisted) | none |
| ✅ full | `web` | search, scrape, pdf_extract | keyless (SerpAPI optional) |
| ✅ full | `github` | search_repos, list/create_issue, read_file | `VESPER_GITHUB_TOKEN` |
| ✅ full | `slack` | post, read | `VESPER_SLACK_BOT_TOKEN` |
| ✅ full | `notion` | create_page, search, append | `VESPER_NOTION_API_KEY` |
| ✅ full | `google` | gmail, drive, docs, sheets, calendar, tasks | **shared OAuth** |
| 🔌 drop-in | `meta` | whatsapp.send, instagram.post, facebook, messenger | reuses Selenium agents |
| 🔌 drop-in | `discord` | send | webhook or bot token |
| 🔌 drop-in | `trello` | create_card, list_boards | key + token |
| 🔌 drop-in | `linear` | create/list_issue | API key |
| 🔌 drop-in | `gitlab` | search_projects, create_issue | token |
| 🔌 drop-in | `docker` | list, start, stop, logs | none (local daemon) |
| 🔌 drop-in | `maps` | geocode, directions, nearby | API key (browser fallback) |
| 🔌 drop-in | `youtube` | search, play | keyless (Data API optional) |
| 🔌 drop-in | `browser` | open, task (autonomous) | none |

All connectors share **one** contract, so "drop-in" ones differ only in body
depth, not shape. Unconfigured connectors stay registered and report
`not configured` via `--health`; they never block startup.

---

## Writing a plugin (no core edits)

Drop a folder in `vesper_os/connectors/<name>/`:

```
connectors/myapp/
├── __init__.py
├── manifest.py      # exports MANIFEST
└── connector.py     # the implementation
```

`manifest.py`:
```python
from vesper_os.core.manifest import Manifest
MANIFEST = Manifest(
    name="myapp",
    version="1.0.0",
    connector_class="vesper_os.connectors.myapp.connector:MyAppConnector",
    description="What MyApp does.",
    auth="apikey", env_vars=["TOKEN"], pip_requires=["requests"],
)
```

`connector.py`:
```python
from vesper_os.core.connector import Connector, ToolParam, ToolResult, ToolSpec

class MyAppConnector(Connector):
    name = "myapp"
    def on_load(self):
        self.token = self.require_secret("TOKEN")     # VESPER_MYAPP_TOKEN
    def tools(self):
        return self.bind_tools([
            ToolSpec(
                name="myapp.do_thing",
                description="Do a thing in MyApp.",
                params=[ToolParam("what", "string", "what to do", required=True)],
                returns="value=result; data.url",
                examples=["do a thing in myapp", "myapp this"],
                handler=self._do,
            ),
        ])
    def _do(self, what):
        return ToolResult.success(value="done", summary=f"Did {what}.", url="...")
```

The manager auto-discovers it on next start. `examples=[...]` feed the semantic
router so paraphrases reach your tool.

---

## OAuth & credential setup

**Convention:** every secret is `VESPER_<CONNECTOR>_<FIELD>` (e.g.
`VESPER_SLACK_BOT_TOKEN`). Bare names you already have (e.g. `GITHUB_TOKEN`) are
also accepted as a fallback.

- **Google (one login unlocks Gmail/Drive/Docs/Sheets/Calendar/Tasks):**
  1. In Google Cloud Console, enable the Gmail, Drive, Docs, Sheets, Calendar &
     Tasks APIs.
  2. Create an OAuth client of type **Desktop app** and download its JSON.
  3. Save it to `vesper_os/runtime/tokens/google_client_secret.json` (or set
     `VESPER_GOOGLE_CLIENT_SECRET_FILE`).
  4. The first time a Google tool runs, a browser opens for consent; the token is
     cached at `runtime/tokens/google.json` and auto-refreshed thereafter.
- **Slack:** create an app → bot token (`xoxb-…`) with `chat:write`,
  `channels:read`, `channels:history` → `VESPER_SLACK_BOT_TOKEN`.
- **Notion:** create an internal integration → secret → `VESPER_NOTION_API_KEY`;
  share a parent page with it and set `VESPER_NOTION_PARENT_PAGE`.
- **GitHub:** a fine-grained or classic PAT → `VESPER_GITHUB_TOKEN`.

See `config/.env.example` for the full list.

---

## External MCP servers (hybrid mode)

VESPER OS can also mount *real* Model Context Protocol servers and expose their
tools alongside the native ones (namespaced `ext.<server>.<tool>`). Declare them
in `external/servers.json`:

```json
{ "servers": [
  { "name": "fetch", "enabled": true, "command": ["uvx", "mcp-server-fetch"] }
]}
```

Then run with `--mount-external` (or `VESPER_OS_MOUNT_EXTERNAL_MCP=true`). The
manager performs the JSON-RPC `initialize → tools/list → tools/call` handshake
and the planner treats those tools identically to in-process ones.

---

## Testing

```bash
pytest vesper_os/tests              # registry, planner (MockLLM), executor, connectors
python -m vesper_os --text "remind me tomorrow to call mom" --plan-only
```

`--dry-run` skips side-effecting calls but still runs read-only tools
(`web.search`, etc.) for real, exercising the full planner → executor →
`${}`-substitution path with no credentials.

---

## Web UI (the orb dashboard)

`vesper-rishu-main/` is a React / TanStack Start dashboard. It talks to the
backend through a single WebSocket bridge, `vesper_bridge.py` (project root),
which holds one `VesperOS` instance and therefore fronts **both** halves of the
project — the MCP connectors/planner *and* the `vesper.py` monolith (Kokoro
TTS, wake-word + STT, vision) reached via the `LegacyBridge`.

```bash
# 1. backend bridge  →  ws://127.0.0.1:8765
pip install -r vesper_os/requirements.txt   # adds `websockets`
python vesper_bridge.py

# 2. web UI  →  http://localhost:8080
cd vesper-rishu-main && npm install && npm run dev
```

On Windows, `start_vesper_ui.bat` (project root) launches both.

**The orb.** Click it to **start** VESPER; click again to **stop**. Once
started it runs the hands-free loop: wait for a wake word (`"hey vesper"`),
listen, plan + chain tools, then speak the reply (Kokoro). Voice I/O runs
server-side on the bridge machine's mic/speakers — the orb is the live
indicator (idle / listening / thinking / speaking) and control.

**What each panel drives (live):** MCPs (list/enable/disable/add-credentials for
every connector), Tools (browse the registry, run any tool with an args form),
Chat (`VesperOS.handle()` — plans and chains tools, streaming activity), Files
(the `filesystem` connector), Settings (Gemini key/model applied live, plus
subsystem diagnostics), Timeline (this session's transcript + tool events).
Knowledge, Projects and Feedback are lighter in this build.

### Bridge WebSocket protocol

Client → server: `start{mode}` · `stop` · `interrupt` · `text{message}` ·
`agent_select{agent}` · `mcp_list` · `mcp_toggle{name,enable}` ·
`secret_set{connector,key,value}` · `config_set{key,value}` · `tools_list` ·
`tool_run{tool,args}` · `health`.

Server → client: `hello` · `state{state}` · `listening`/`thinking`/`speaking{text}`/`speaking_end`
· `transcript{text}` · `reply{text}` · `tool{tool,sub,icon,color,ok}` ·
`notification{title,body}` · `mcp_list{connectors}` · `tools_list{tools}` ·
`health{diagnostics}` · `tool_result{ok,value,summary,data,error}`.

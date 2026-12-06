# Vesper Forge — the self-learning coding loop

Vesper Forge is an external learning/memory layer, not a model fine-tuner. It
uses the configured Gemini cloud model. It records every coding attempt
Vesper makes, retrieves relevant past attempts before the next one, and closes
the loop with a bounded self-repair cycle:

```
learn concept -> implement -> run/test -> get error -> debug -> fix
   -> save lesson -> retrieve that lesson next time
```

## What it does

- Stores every coding attempt (plan, files touched, commands run, errors,
  fixes, final lesson) in SQLite, with an append-only JSONL backup.
- Retrieves relevant past lessons for a new task via keyword/tag/error/path
  search, using a BM25-style lexical scorer that needs no extra dependency,
  with an optional embedding-based re-ranking pass if an `embed_fn` is
  supplied.
- Converts every failure into a structured lesson via a small catalog of
  common error signatures (`ModuleNotFoundError`, `SyntaxError`, port conflicts,
  etc.), so even a single run still produces something useful.
- Runs a bounded self-repair loop (default 3 iterations): run a command, and
  on failure, retrieve similar past fixes, ask the configured Gemini model for a
  patch, apply it to the target file, and retry.
- Ships a **practice mode** that gives Vesper a task, generates an
  implementation in a disposable sandbox folder, and learns from the result —
  without touching the real project.

## Architecture

```
vesper_os/forge/
  models.py        CodingRecord / ErrorLesson dataclasses
  storage.py        LearningStore — SQLite + JSONL export/import
  retrieval.py       LessonRetriever — BM25 scorer + optional embeddings
  errors.py          classify_error() / build_error_lesson() — error catalog
  session.py         CodingSession / CodingSessionTracker — wraps one task
  gemini_fixer.py      GeminiFixer — Gemini client for generated patches
  repair.py          SelfRepairLoop — run/fail/retrieve/fix/retry, bounded
  practice.py         PracticeMode — sandboxed generate-run-fix-learn
  forge.py            Forge — one facade wiring all of the above
  cli (in __main__.py)  `python -m vesper_os forge ...`
  api.py             optional standalone FastAPI app
```

Everything under `vesper_os/forge/` is additive: it imports the existing
`TerminalConnector` (`vesper_os/connectors/terminal/connector.py`) to run
commands — reusing its allowlist/denylist safety — rather than shelling out
itself, and reuses the same `GEMINI_API_KEY` that `vesper.py` already uses.
It does not modify `vesper.py`, the `SelfPatcher` (VS Code + Claude Code
keystroke automation) feature, or any existing intent/dispatch code.

## Commands

```bash
# Give Vesper a small task to attempt in a sandbox and learn from
python -m vesper_os forge practice "Build a small FastAPI health endpoint and test it"

# Retrieve past lessons relevant to a query (optionally filter by tag)
python -m vesper_os forge lessons "FastAPI error"
python -m vesper_os forge lessons "port in use" --tags python,server --limit 10

# Back up the learning store to JSONL (for later fine-tuning / inspection)
python -m vesper_os forge export

# Print aggregate stats: total records, by status, average confidence
python -m vesper_os forge stats

# Optional REST API (requires `pip install fastapi uvicorn`)
python -m vesper_os forge serve --port 8791
```

## Database schema

SQLite table `coding_records` at `vesper_os/runtime/vesper_forge/learning.db`,
one row per `task_id`:

| column | type | notes |
|---|---|---|
| `task_id` | TEXT PK | |
| `timestamp` | TEXT | ISO 8601 |
| `user_request` | TEXT | |
| `tags` | TEXT (JSON list) | |
| `initial_plan` | TEXT | |
| `files_read` / `files_changed` | TEXT (JSON list) | |
| `diff_summary` | TEXT | |
| `commands_run` / `command_outputs` | TEXT (JSON list) | |
| `errors_seen` | TEXT (JSON list) | |
| `root_cause_analysis` | TEXT | |
| `fixes_attempted` | TEXT (JSON list) | |
| `final_fix` | TEXT | |
| `test_results` | TEXT | |
| `final_status` | TEXT | `success` \| `failed` \| `partial` |
| `lesson_learned` | TEXT | |
| `reusable_pattern` | TEXT | |
| `when_to_reuse` | TEXT | |
| `confidence_score` | REAL | 0.0–1.0 |

List-typed fields are stored as JSON text and transparently (de)serialized by
`CodingRecord.to_row()` / `from_row()`. Append-only backups live at
`vesper_os/runtime/vesper_forge/logs/learning.jsonl` (one line per save) and
`logs/export.jsonl` (full snapshot from `forge export`).

## How retrieval works

`LessonRetriever.get_relevant_lessons(query, tags=None, limit=5)`:

1. Optionally filters records to those matching all requested tags.
2. Scores every remaining record against the query with a BM25-style lexical
   scorer over a bag of words built from the request, tags, root-cause
   analysis, errors, lesson, reusable pattern and touched file paths — no
   external dependency required.
3. If an embedding function is supplied (e.g. `VesperOS.bridge.embed`), blends
   a cosine-similarity score 50/50 with the lexical score.
4. Returns the top `limit` records.

`search_by_error(error_message)` and `search_by_path(path_fragment)` offer
narrower, more literal lookups for the self-repair loop and CLI.

## How self-repair works

`SelfRepairLoop.run(session, command, target_file=None, max_iterations=3)`:

1. Run `command` via the terminal connector.
2. On success: save a `success` lesson and stop.
3. On failure: classify the error (`errors.classify_error`), record the root
   cause, and — if a `target_file` was given and iterations remain — ask
   `GeminiFixer` for a patch, seeded with the most relevant past lessons.
4. Apply the patch (overwrite `target_file` only — never anything else) and
   retry from step 1.
5. Stop after `max_iterations` (default 3, never unbounded), or when Gemini is
   unreachable / returns no usable code block. Always saves a lesson,
   `success`, `partial` (a fix was applied but never confirmed working), or
   `failed`.

## Safety limits

- Never deletes files; only ever writes to the single `target_file` handed to
  the repair loop.
- Commands run through `TerminalConnector`, which enforces an executable
  allowlist and a destructive-pattern denylist.
- Self-repair is hard-capped at `max_iterations` (default 3) — it cannot loop
  forever or apply unlimited changes.
- No API keys required anywhere in this feature; the only network call is to
  the Gemini API, and every call fails soft (falls back to the heuristic error
  catalog) if the API key or service is unavailable.
- Practice mode only ever writes inside its own disposable sandbox directory
  (`vesper_os/runtime/vesper_forge/sandbox/<task_id>/`), never the real project.

## Future upgrade path

- Swap the BM25 fallback for full embedding-based retrieval once a persistent
  vector store (e.g. Chroma) is wired into `vesper_os` for real.
- Promote `reusable_pattern` / `when_to_reuse` records into a small graph DB
  once lesson volume makes cross-lesson relationships (this error usually
  follows that one) worth modeling explicitly.
- Export (`forge export`) already produces clean JSONL; a future LoRA
  fine-tuning pass could filter to `final_status == "success"` records and
  turn `(user_request, errors_seen, final_fix)` into supervised examples.
- Wire the FastAPI app (`forge.api`) into the Orb Command Center UI so lessons
  and live repair progress are visible without the CLI.

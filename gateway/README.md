# VESPER AI Gateway

A production-grade, multi-provider **AI gateway**. Clients hold **one** VESPER API
key (`vsp_…`) and never talk to Gemini / OpenAI / Anthropic / Groq / DeepSeek /
Kimi / GLM directly. The gateway authenticates, enforces the
subscription, rate-limits, **intelligently routes** the request to the best
provider, streams the response, tracks usage/cost, and fails over automatically.

```
Frontend → Gateway (FastAPI)
            → Auth (API key / JWT)
            → Subscription + feature gate
            → Rate limiter
            → Quota / usage tracking
            → Intelligent model router  ──┐
            → Provider adapters           │ Gemini · OpenAI · Anthropic · Groq
            → Execute w/ fallback + circuit breaker · DeepSeek · Kimi · GLM
```

## Why it's built this way (architecture decisions)

- **One uniform `ProviderAdapter` contract** (`generate / stream / vision /
  embeddings`, capabilities, pricing). Adding a provider = one file + one line in
  the registry. Nothing else imports a concrete provider. *(SOLID: DIP + OCP.)*
- **Router is pure & data-driven.** It makes **no** network calls — it combines a
  zero-cost heuristic classifier, `config.yaml` (candidates + scoring weights),
  live provider stats, the user's plan, and provider availability into a ranked
  fallback chain. Retuning routing = edit YAML + hit the reload endpoint. No
  redeploy, no code change.
- **AUTO is the default.** Users never pick a model. Every request is classified
  (code / math / reasoning / creative / translation / research / vision /
  long-context / chat) and scored on quality · uptime · latency · cost.
- **Stats + circuit breaker are one in-memory object**, read by the router for
  scoring and written by the executor after every call — so routing *learns*
  (success rate, EWMA latency) and trips open on failing providers.
- **Security**: API keys stored only as peppered HMAC-SHA256 + indexed prefix +
  last4; passwords as argon2id; JWT for the dashboard plane; all secrets from env.
- **Zero-infra default**: SQLite + in-memory cache/rate-limit out of the box;
  set `DATABASE_URL` (Postgres) and `REDIS_URL` to scale horizontally — no code
  change.

## Layout

```
app/
  core/         config · logging · security · errors · metrics
  db/           models · async session · (migrations/ via Alembic)
  providers/    base (contract) · registry · {gemini,openai,anthropic,groq,
                deepseek,moonshot(kimi),zhipu(glm)} · openai_compat
  router/       classifier · policy · router · config.yaml
  repositories/ data-access (users · api_keys · usage · stats)
  services/     auth · keys · subscription · rate_limiter · circuit_breaker ·
                cache · usage · inference (execute-with-fallback)
  schemas/      pydantic request/response models
  api/          deps · routes/{auth,keys,chat,embeddings,usage,observability}
  config/       plans.yaml
  main.py       app factory + lifespan
scripts/seed.py  tests/  migrations/
```

## Quickstart

**One command does everything** — virtualenv, dependencies, `.env`, database
migration, and it provisions your VESPER API key automatically. The *only* thing
you must do first is set `GEMINI_API_KEY` in `.env`; Gemini is the default
provider for the cloud-only setup.

```bash
cd gateway

# Windows: double-click run.bat, or:
run.bat

# Git Bash / macOS / Linux:
./run.sh                 # PORT=9000 ./run.sh for a custom port
```

That's it. The script prints your key and saves it to **`API_KEY.txt`**. Then
call it (OpenAI-style, but one VESPER key):

```bash
curl -s localhost:8080/v1/chat/completions \
  -H "Authorization: Bearer $(cat API_KEY.txt)" \
  -H "Content-Type: application/json" \
  -d '{"messages":[{"role":"user","content":"Write a haiku about routers"}]}'
```

> **Adding cloud providers:** open `.env`, paste any of `GEMINI_API_KEY`,
> `OPENAI_API_KEY`, `GROQ_API_KEY`, … and restart. The router auto-detects which
> are configured and skips the blank ones. Check live status at
> `GET /v1/providers/status`.

<details><summary>Prefer to run the steps manually?</summary>

```bash
python -m venv .venv && .venv/Scripts/pip install -r requirements.txt
cp .env.example .env
alembic upgrade head
python -m scripts.seed --plan pro --admin   # prints a vsp_ API key
uvicorn app.main:app --port 8080
```
</details>

Streaming (SSE): add `"stream": true`. Force a mode with
`"mode": "auto|fast|cheap|best|offline"`, or pin `"model": "..."`.

## Key endpoints

| Method | Path | Auth | Purpose |
|---|---|---|---|
| POST | `/v1/auth/register` `/login` | – | Dashboard JWT |
| POST/GET/DELETE | `/v1/keys` `/v1/keys/{id}/rotate` | JWT | API key create/list/rotate/revoke |
| POST | `/v1/chat/completions` | API key | Chat (AUTO-routed, streaming) |
| POST | `/v1/embeddings` | API key | Embeddings |
| GET | `/v1/me` `/v1/usage` | API key | Account + usage/cost |
| GET | `/v1/providers` `/v1/providers/status` | API key | Catalogue + live health/circuit |
| POST | `/v1/admin/router/reload` | admin JWT | Hot-reload routing config |
| GET | `/health` `/health/ready` `/metrics` | – | Liveness · readiness · Prometheus |

## Adding a provider

1. Create `app/providers/foo.py` subclassing `ProviderAdapter` (or
   `OpenAICompatAdapter` for OpenAI-style APIs) — set `name`, `models`,
   `capabilities()`, `is_available()`.
2. Add it to `_ADAPTER_CLASSES` in `app/providers/registry.py`.
3. Reference its models under the relevant `tasks:` in `app/router/config.yaml`.

No other code changes. Run `pytest` to verify.

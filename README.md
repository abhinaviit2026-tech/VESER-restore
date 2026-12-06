# VESER Windows restore snapshot

VESER is a voice-first Windows assistant with a React desktop UI, a Python automation backend and a companion Android app. This snapshot captures the current source, UI assets, Android resources, dependency versions and setup scripts. Keep it as a ZIP for restore or clone the private repository for development.

## Restore on Windows

1. Extract the ZIP to a new folder. Open that folder in Codex if you want help rebuilding or checking the installation.
2. Copy `.env.example` to `.env`. Set your Gemini credential and the keys for integrations you use. For the standalone Gemini Live server, use the corresponding example under `v` or set `GEMINI_API_KEY` for the launching process. Keep the voice, vision and task key files local if you use separate Gemini accounts.
3. Double-click `install.bat` to download dependencies. It creates isolated Python environments, installs Node packages from their locks, retrieves pinned automation dependencies and installs Playwright Chromium. Python 3.12 is the main runtime. SAARTHI Repair uses Python 3.14. The main lock preserves the current CUDA PyTorch wheels. NVIDIA functionality also needs a compatible driver.
4. Double-click `launch.bat`. The launcher runs setup as needed, starts the local services and opens the VESER UI. Its existing endpoint checks report which services started successfully.
5. Sign into social and OAuth integrations locally. Configure optional services such as Docker Desktop, Temporal, Blender, Google OAuth and the Android SDK only if those features are needed.

`launch.bat --install-only` sets up dependencies without starting the app. `launch.bat --check` runs the launcher preflight and connector health. For the optional AI Gateway, use its `.env.example`, configure provider keys, and run its Alembic migrations before starting the gateway. See [Gateway setup](gateway/README.md). To build Android, open `JarvisRemote2` in Android Studio, let it set the SDK path and build with `gradlew.bat :app:assembleDebug`. Existing signed-device installs may require the original signing key.

## Desktop UI

| Surface | How it works |
| --- | --- |
| Home and orb | The React app presents Nexia and SAARTHI visuals, startup audio and an orb for Gemini Live. Vite starts one shared Python voice backend over WebSocket. Orb activation, typed input and wake routes use that bridge. |
| Wake and voice | The local microphone listener uses faster-whisper `tiny.en` and recognizes `wake up` and `wake up vesper daddys home`. Gemini Live handles conversational input and tools. The UI offers Fish, Gemini and Windows SAPI output. Remote voices require their own credentials and working audio devices. |
| Chat | Typed commands share backend routing with speech. Replies, web sources, task completion and conversation state appear in the UI. |
| Work and System Console | Six work groups cover creation, desktop control, communications, automation, integrations and system vision. The console exposes service status and controls by category. |
| Integrations and background tasks | The Integration Hub displays service readiness. Agent Tasks reports progress and artifacts from research, website and other delegated jobs. |
| Action Mode, Workspace Brain and Continuity Core | UI surfaces attach action status, workspace context, local memory and session recap to the live assistant. State is regenerated on a new install or restored from a separate personal backup. |
| Atlas | Desktop map UI for place search, saved places, route calculation and mobile handoff through the Atlas service. See [Atlas](docs/vesper-atlas.md). |
| Product and food panels | Product comparisons and the Swiggy panel render backend results and account-dependent actions. |
| Game Library | Lists locally discovered games and exposes launch and search actions. Game binaries are installed separately. |

## Automation and creation

| Area | How it works |
| --- | --- |
| VESER OS tool orchestration | The semantic layer normalizes English and Hinglish requests, shortlists registered tools, and builds a dependency-aware plan. The executor passes earlier results to later steps and emits progress and a reply. |
| Windows and files | Local modules open apps and windows, arrange pairs, locate files through a generated disk index, and handle clipboard, audio, display, downloads, screen context and supported Windows controls. Webcam gestures are separate from 3D model manipulation. |
| Research and websites | Background jobs collect sources or generate site files, register progress on the bridge and can serve a local preview. Preview checks use Playwright. New files and previews are stored under runtime directories. |
| DesignForge | Voice or text starts a 3D job. Depending on configuration, catalog retrieval, Blender templates, or separately configured image-to-3D workers produce a GLB and associated previews or export formats. Jobs report progress through the bridge. The desktop and phone can exchange a job's model-view pose. See [DesignForge](docs/DESIGNFORGE.md). |
| AR Studio | Uses a camera hand-landmark worker, model loading and fitting logic to display wearable models. The gesture model is acquired when needed. |
| Forge and workflow skills | Forge contains developer repair and practice flows. The workflow store and replay engine persist actions and run saved workflows. [Forge guide](docs/VESPER_FORGE.md). |
| Communications | Supported paths include WhatsApp via desktop/browser, an isolated Instagram Browser Use worker, Gmail OAuth/MCP, notification and scheduling tools, and call audio handling. Account authorization and current service availability determine which actions work. |
| External integrations | Connector source covers web, GitHub, GitLab, Gmail, Drive, Docs, Sheets, Calendar, Tasks, Slack, Notion, Discord, Trello, Linear, Maps, YouTube, Meta, Docker, Qdrant memory, Temporal, OpenHands, Browser Use, and GPT Researcher. External MCP entries use their configured subprocesses or services. [Connector architecture](vesper_os/README.md). |
| AI Gateway | Separate FastAPI gateway with OpenAI-shaped chat, embeddings and model APIs, provider adapters, user authentication, usage and health routes. Configure providers and database setup in [gateway](gateway/README.md). |

## Android and service layout

`JarvisRemote2` contains pairing, voice and chat, command history, notifications, phone and social flows, app control, music, Atlas, the Nexia home UI, screen mirroring and the model viewer. Pair via the command service using the Windows machine's reachable address. WebView logins, microphone, location, notification and accessibility permissions belong to the Android device. Remote screen control and live mirroring require the paired services and appropriate permissions.

| Default port | Service |
| --- | --- |
| 5173 | Vite desktop UI |
| 8765 | Shared voice, task and event WebSocket |
| 5000 | Android pairing, commands and mobile model/social routes |
| 8766 | Screen streaming and input control |
| 8770 | Call audio WebSocket |
| 8771 | Atlas routes and device handoff |
| 3000 | Standalone Gemini Live demo |
| 8080 or 8081 | Optional AI Gateway |

## Models and restore boundaries

The code and examples preserve the configured model identifiers, including Gemini chat `gemini-2.5-flash`, standalone Live `gemini-3.1-flash-live-preview`, dedicated voice `gemini-3.8-live` where configured, and local wake `tiny.en`. Hosted access depends on account and region. Weight files, model checkpoints, CUDA wheels, browser runtimes and generated 3D outputs are stored or downloaded separately. See [restore details](docs/RESTORE.md) for upstream versions and any components that need setup.

The archive contains no account credentials, browser sessions, machine-local database, Git history, compiled desktop installer or old personal jobs. Original mobile assets, small audio and textures remain in the source snapshot. The standalone embedded Nexia HTML is represented by the modular `NEXIA_Final` project and the bundled app's Nexia assets.

## Start a restore with Codex

> Restore VESER from this snapshot. Read README.md and docs/RESTORE.md first. Keep the supplied desktop and Android UI, model settings and feature paths. Install dependencies from the supplied locks, keep credentials local, run launcher and feature smoke checks, and report each service or feature that needs external configuration. Do not delete any existing checkout or replace existing accounts and app data.

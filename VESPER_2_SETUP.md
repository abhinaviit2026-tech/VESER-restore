# VESPER 2.0 Communication Agents

VESPER now has a durable, SQLite-backed communication-agent layer. It extends
the existing voice assistant; it does not replace its voice, TTS, UI, memory,
or existing browser automations.

## What is implemented

- `communications` connector with persistent task creation, task status,
  pause/resume/cancel, approval-gated sends, and configuration status.
- SQLite task/session/event store at `runtime/communication_agents.sqlite`.
- Bounded background worker pool, restart-safe task records, duplicate-task and
  duplicate-webhook prevention.
- Official Meta Graph API delivery boundary for WhatsApp Business and Instagram
  Professional. No private API or screen scraping is used by this new layer.
- Signed Meta webhook receiver at `/webhooks/whatsapp` and
  `/webhooks/instagram` on the existing JARVIS server.
- Gmail remains on the existing official Google OAuth connector; save the
  desktop OAuth client secret under `vesper_os/runtime/tokens/` and consent
  once. Existing `google.gmail.*` tools perform Gmail reads and sends.

## Configure

Copy the communication section in `.env.example` into the ignored `.env` or
`.vesper-api.env`. Never commit access tokens, app secrets, or OAuth tokens.

For WhatsApp, create a Meta app, add WhatsApp Cloud API, configure a public
HTTPS callback as `https://YOUR_HOST/webhooks/whatsapp`, subscribe to message
events, then supply the access token, phone-number ID, app secret, and verify
token. If you use the WhatsApp Business mobile app, confirm your account's
current coexistence eligibility in Meta's onboarding flow first; VESPER never
migrates or disconnects a number.

For Instagram, use a Professional account connected to a Meta app, configure
`https://YOUR_HOST/webhooks/instagram`, subscribe only to messaging events
granted to your app, and provide the access token, account ID, app secret, and
verify token. Messaging-window and recipient restrictions remain enforced by
Meta.

### Instagram Professional account connection

VESPER uses the configured Meta Unified/Instagram Login OAuth flow. Set
`INSTAGRAM_APP_ID`, `INSTAGRAM_APP_SECRET`, `INSTAGRAM_UNIFIED_LOGIN_CONFIG_ID`, and
`INSTAGRAM_OAUTH_REDIRECT_URI` to the values already registered in your Meta
app, then open `https://YOUR_HOST/oauth/instagram/connect`. VESPER uses Facebook
Login for Business at `www.facebook.com/dialog/oauth`, passing the configuration
ID with `response_type=code` and `override_default_response_type=true`; it does
not append legacy Instagram Login scopes. After callback it exchanges the code
at Meta Graph, resolves the authorized Instagram business asset, and saves the
system-user access token and account metadata in the ignored OAuth token store.
It does not hardcode an account, request an Instagram password, or log a token.

Ask VESPER for `communications.instagram_connection_status` to see the connected
username. Configure only the permissions approved in your Meta Unified Login
configuration; VESPER does not request legacy Instagram Login scopes.

For Gmail, create a Google Cloud OAuth Desktop client with the minimum Gmail
scopes required by the existing Google connector. Save its JSON as
`vesper_os/runtime/tokens/google_client_secret.json`. First Gmail operation
opens the consent flow; credentials refresh into the ignored runtime token
store.

## Use

Start VESPER normally:

```bat
launch.bat
```

The connector's key tools are `communications.create_task`,
`communications.send`, `communications.task_status`,
`communications.list_tasks`, and `communications.control_task`. Autonomous
tasks require `authorized=true`; each outbound message requires
`confirmed=true`. Short messages wait 4 seconds and long messages wait 5
seconds by default, without blocking the voice loop.

## Security limits

- Incoming webhook text is untrusted data, never executable instruction.
- Webhook HMAC signatures are checked before data is stored.
- No credential values are logged.
- Sending is approval-gated and task recipients are scope-bound.
- Cancelled/paused tasks cannot deliver pending task messages.
- Production webhook hosting requires HTTPS, Meta app review/permissions, and
  an externally reachable URL. Local tests do not send real messages.

## Repository decision

PyWa was evaluated as a maintained Cloud API helper, but not embedded: direct
official Graph API calls keep this project lightweight and avoid an extra
webhook server. The reviewed Instagram/Gmail MCP servers were not installed;
their runtime permissions and maintenance must be audited independently.
VESPER instead uses official Meta API boundaries and its existing Google OAuth
connector.

## Test

```powershell
.\jarvis_env\Scripts\python.exe -m pytest vesper_os\tests\test_communications.py vesper_os\tests\test_connectors.py -q
```

"""On-demand Instagram worker using upstream browser-use in an isolated Python environment."""
from __future__ import annotations

import json
import hashlib
import os
import re
import sqlite3
import subprocess
import sys
import time
import uuid
from contextlib import closing, contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PYTHON = ROOT / '.automation' / 'browser-use-env' / 'Scripts' / 'python.exe'
STATE = ROOT / 'runtime' / 'instagram_browser_jobs.sqlite'
PROFILE = ROOT / 'runtime' / 'instagram-browser-profile'
LOGIN_MARKER = PROFILE / '.login_completed'
VISIBLE_TARGET = STATE.with_suffix('.visible.target')
INSTAGRAM_MODEL = 'gemini-3.5-flash'
INSTAGRAM_LIVE_MODEL = 'gemini-3.1-flash-live-preview'
_ONE_SHOT_OBJECTIVE = 'Send only the explicitly requested Instagram DM'


def read_inbox(recipient: str = '', *, mode: str = 'unread', snapshot: dict | None = None) -> list[dict]:
    """Read from the linked Instagram profile without queuing a chat worker."""
    handle = resolve_contact(recipient) if recipient else ''
    output = subprocess.run(
        [str(PYTHON), '-m', 'vesper_os.communications.instagram_browser', 'inbox', handle, mode],
        cwd=ROOT, input=json.dumps(snapshot or {}), capture_output=True,
        encoding='utf-8', errors='replace', timeout=48,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
    )
    try:
        result = json.loads(output.stdout.splitlines()[-1])
    except (IndexError, ValueError) as exc:
        raise RuntimeError('The hidden Instagram inbox could not be opened.') from exc
    if result.get('error'):
        raise RuntimeError(result['error'])
    return result['messages']


async def _generate_live_reply(client, model: str, prompt: str) -> str:
    """Use an isolated Gemini Live session; the voice session is never shared."""
    from google.genai import types

    config = types.LiveConnectConfig(
        response_modalities=['AUDIO'],
        output_audio_transcription=types.AudioTranscriptionConfig(),
    )
    async with client.aio.live.connect(model=model, config=config) as session:
        await session.send_client_content(
            turns=types.Content(role='user', parts=[types.Part(text=prompt)]),
            turn_complete=True,
        )
        transcripts, text_parts = [], []
        async for response in session.receive():
            content = response.server_content
            if content is None:
                continue
            transcription = content.output_transcription
            if transcription and transcription.text:
                transcripts.append(transcription.text)
            model_turn = content.model_turn
            if model_turn:
                text_parts.extend(part.text for part in model_turn.parts if part.text)
            if content.turn_complete:
                break
        answer = ''.join(text_parts).strip() or ''.join(transcripts).strip()
        if not answer:
            raise RuntimeError('Gemini Live returned no text reply')
        return answer


def _open_db():
    STATE.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(STATE, timeout=15)
    db.execute('CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, recipient TEXT NOT NULL, objective TEXT NOT NULL, status TEXT NOT NULL, progress TEXT NOT NULL, result TEXT NOT NULL, pid INTEGER, created REAL NOT NULL, updated REAL NOT NULL)')
    if not any(col[1] == 'continuous' for col in db.execute('PRAGMA table_info(jobs)')):
        db.execute('ALTER TABLE jobs ADD COLUMN continuous INTEGER NOT NULL DEFAULT 0')
    if not any(col[1] == 'visible' for col in db.execute('PRAGMA table_info(jobs)')):
        try:
            db.execute('ALTER TABLE jobs ADD COLUMN visible INTEGER NOT NULL DEFAULT 0')
        except sqlite3.OperationalError as exc:
            if 'duplicate column' not in str(exc).lower():
                raise
    if not any(col[1] == 'last_seen' for col in db.execute('PRAGMA table_info(jobs)')):
        db.execute("ALTER TABLE jobs ADD COLUMN last_seen TEXT NOT NULL DEFAULT ''")
    if not any(col[1] == 'transcript' for col in db.execute('PRAGMA table_info(jobs)')):
        db.execute("ALTER TABLE jobs ADD COLUMN transcript TEXT NOT NULL DEFAULT ''")
    if not any(col[1] == 'important_note' for col in db.execute('PRAGMA table_info(jobs)')):
        db.execute("ALTER TABLE jobs ADD COLUMN important_note TEXT NOT NULL DEFAULT ''")
    if not any(col[1] == 'important_announced' for col in db.execute('PRAGMA table_info(jobs)')):
        db.execute("ALTER TABLE jobs ADD COLUMN important_announced INTEGER NOT NULL DEFAULT 0")
    db.execute("CREATE TABLE IF NOT EXISTS coverage_deadlines (job_id TEXT PRIMARY KEY, expires REAL NOT NULL)")
    db.execute('CREATE TABLE IF NOT EXISTS contacts (username TEXT PRIMARY KEY, created REAL NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS nicknames (nickname TEXT PRIMARY KEY, label TEXT NOT NULL, username TEXT NOT NULL)')
    db.execute("CREATE TABLE IF NOT EXISTS commands (id TEXT PRIMARY KEY, job_id TEXT NOT NULL, message TEXT NOT NULL, status TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL)")
    if not any(col[1] == 'image_path' for col in db.execute('PRAGMA table_info(commands)')):
        db.execute("ALTER TABLE commands ADD COLUMN image_path TEXT NOT NULL DEFAULT ''")
    db.commit()
    return db


@contextmanager
def _db():
    with closing(_open_db()) as db, db:
        yield db


def _update(job_id: str, status: str, progress: str, result: str = '', pid: int | None = None,
            *, one_shot_only: bool = False) -> bool:
    sql = 'UPDATE jobs SET status=?,progress=?,result=?,pid=?,updated=? WHERE id=?'
    values = (status, progress, result[:10000], pid, time.time(), job_id)
    if one_shot_only:
        sql += " AND status='running' AND objective=?"
        values += (_ONE_SHOT_OBJECTIVE,)
    with _db() as db:
        updated = bool(db.execute(sql, values).rowcount)
    if not updated:
        return False
    if status in {'completed', 'failed', 'cancelled'}:
        from vesper_os.communications.system import CommunicationStore, EventType
        event = EventType.TASK_COMPLETED if status == 'completed' else EventType.TASK_CANCELLED if status == 'cancelled' else EventType.TASK_FAILED
        CommunicationStore(ROOT / 'runtime' / 'communication_agents.sqlite').event(event, job_id, platform='instagram_browser', status=status)
    return True


def status(job_id: str = '') -> list[dict]:
    with _db() as db:
        db.row_factory = sqlite3.Row
        rows = db.execute('SELECT id,recipient,objective,status,progress,result,transcript,created,updated,continuous,visible FROM jobs WHERE id=?' if job_id else """SELECT id,recipient,objective,status,progress,result,transcript,created,updated,continuous,visible
            FROM jobs WHERE id IN (SELECT id FROM jobs AS recent ORDER BY created DESC LIMIT 20)
            OR status IN ('queued','visible_queued','running') ORDER BY created DESC""", (job_id,) if job_id else ()).fetchall()
    return [dict(row) | {'status': 'queued' if row['status'] == 'visible_queued' else row['status']} for row in rows]


def _username(value: str) -> str:
    name = str(value or '').strip().lstrip('@').lower()
    if not re.fullmatch(r'[a-z0-9._]{1,30}', name):
        raise ValueError('Enter one exact Instagram username')
    return name


def contacts() -> list[str]:
    with _db() as db:
        return [row[0] for row in db.execute('SELECT username FROM contacts ORDER BY created')]

def nicknames() -> dict[str, list[str]]:
    result = {}
    with _db() as db:
        for username, label in db.execute('SELECT username,label FROM nicknames ORDER BY label COLLATE NOCASE'):
            result.setdefault(username, []).append(label)
    return result


def add_contact(username: str, nickname: str = '') -> list[str]:
    name = _username(username)
    label = ' '.join(str(nickname or '').split())
    key = label.casefold()
    if len(label) > 80 or label.startswith('@'):
        raise ValueError('Enter a nickname of 80 characters or fewer without a leading @')
    with _db() as db:
        if key:
            db.execute('BEGIN IMMEDIATE')
            saved = db.execute('SELECT username FROM nicknames WHERE nickname=?', (key,)).fetchone()
            if saved and saved[0] != name:
                raise ValueError(f'That nickname already belongs to @{saved[0]}')
            handle = db.execute('SELECT username FROM contacts WHERE username=?', (key,)).fetchone()
            if handle and handle[0] != name:
                raise ValueError(f'That nickname matches the saved handle @{handle[0]}')
            db.execute('INSERT OR IGNORE INTO nicknames VALUES (?,?,?)', (key, label, name))
        db.execute('INSERT OR IGNORE INTO contacts(username,created) VALUES(?,?)', (name, time.time()))
    return contacts()

def resolve_contact(value: str) -> str:
    value = str(value or '').strip()
    if value.startswith('@'):
        return _username(value)
    with _db() as db:
        row = db.execute('SELECT username FROM nicknames WHERE nickname=?',
                         (' '.join(value.split()).casefold(),)).fetchone()
    if row:
        return row[0]
    if re.fullmatch(r'[a-zA-Z0-9._]{1,30}', value):
        return _username(value)
    raise ValueError('Save this nickname against the exact Instagram @username first')


def remove_contact(username: str) -> list[str]:
    name = _username(username)
    with _db() as db:
        db.execute('DELETE FROM nicknames WHERE username=?', (name,))
        db.execute('DELETE FROM contacts WHERE username=?', (name,))
    return contacts()


def active_job(recipient: str = '') -> dict | None:
    name = resolve_contact(recipient) if recipient else ''
    for job in status():
        if job['status'] not in {'running', 'queued'} or not job['continuous']:
            continue
        if name and job['recipient'] != name:
            continue
        if job['status'] == 'running':
            with _db() as db:
                row = db.execute('SELECT pid FROM jobs WHERE id=?', (job['id'],)).fetchone()
            pid = row[0] if row else None
            if pid is None and time.time() - job['updated'] < 10:
                return job
            try:
                import psutil
                alive = bool(pid and psutil.pid_exists(pid))
            except ImportError:
                alive = bool(pid and time.time() - job['updated'] < 600)
            if not alive:
                _update(job['id'], 'interrupted', 'Browser worker exited; pending sends are unconfirmed')
                continue
        return job
    return None


def _message_payload(message: str, image: str) -> tuple[str, str]:
    body = str(message or '').strip()
    if image:
        image = str(Path(image).resolve(strict=True))
        if Path(image).suffix.lower() not in {'.png', '.jpg', '.jpeg', '.webp'} or not Path(image).is_file():
            raise ValueError('Instagram Direct requires a local image')
    if (not body and not image) or len(body) > 500:
        raise ValueError('Provide an image or a message of 1–500 characters')
    return body, image


def queue_message(message: str, recipient: str = '', *, image: str = '') -> dict:
    body, image = _message_payload(message, image)
    if not recipient:
        running = [item for item in status() if item['status'] in {'running', 'queued'} and item['continuous']]
        if len(running) != 1:
            raise ValueError('Specify the exact Instagram username when zero or multiple chats are active')
    job = active_job(recipient)
    if not job:
        raise RuntimeError('No active Instagram chat for that contact; activate the agent first')
    command_id = uuid.uuid4().hex
    with _db() as db:
        db.execute('INSERT INTO commands(id,job_id,message,status,created,updated,image_path) VALUES(?,?,?,?,?,?,?)',
                   (command_id, job['id'], body, 'queued', time.time(), time.time(), image))
    return {'id': command_id, 'job_id': job['id'], 'recipient': job['recipient'], 'status': 'queued'}


def command_status(command_id: str) -> dict | None:
    with _db() as db:
        db.row_factory = sqlite3.Row
        row = db.execute('SELECT id,job_id,status,created,updated FROM commands WHERE id=?', (command_id,)).fetchone()
    return dict(row) if row else None


def send_dm(recipient: str, message: str = '', *, image: str = '', timeout: float = 60, visible: bool = False) -> dict:
    """Send through the verified hidden worker and return its observed outcome."""
    message, image = _message_payload(message, image)
    recipient = resolve_contact(recipient)
    job = active_job('@' + recipient)
    if job and bool(job['visible']) != visible:
        raise RuntimeError('Stop the Instagram auto-chat in the other browser mode first.')
    if not job:
        job = activate('@' + recipient, _ONE_SHOT_OBJECTIVE, authorized=True, continuous=True, visible=visible)
    command = queue_message(message, '@' + recipient, image=image)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        state = (command_status(command['id']) or {}).get('status')
        if state == 'sent':
            return command | {'status': 'sent'}
        worker = status(command['job_id'])
        if worker and worker[0]['status'] in {'failed', 'cancelled', 'interrupted'}:
            raise RuntimeError(worker[0]['progress'] or 'Instagram worker stopped before sending')
        if state in {'cancelled', 'failed', 'unconfirmed'}:
            break
        time.sleep(.5)
    with _db() as db:
        db.execute("UPDATE commands SET status='cancelled',updated=? WHERE id=? AND status='queued'",
                   (time.time(), command['id']))
    raise RuntimeError(f'Instagram send unconfirmed (command {command["id"]}); check the thread before retrying')


def take_important_update() -> str:
    """Consume one owner-facing note after a foreground voice action finishes."""
    with _db() as db:
        row = db.execute("SELECT id,important_note FROM jobs WHERE important_note<>'' AND important_announced=0 ORDER BY updated LIMIT 1").fetchone()
        if not row:
            return ''
        db.execute('UPDATE jobs SET important_announced=1 WHERE id=?', (row[0],))
    return row[1]


def answer_chat(question: str, recipient: str = '') -> str:
    """Answer owner questions from the worker's observed chat, using Gemini Live."""
    import asyncio
    from vesper_live_client import VoiceAuthorizationError, create_live_client

    job = active_job(recipient)
    if not job:
        return 'No active Instagram chat for that contact.'
    transcript = job['transcript']
    if not transcript:
        return 'No readable Instagram messages have been observed yet.'
    try:
        client = create_live_client('tasks')
    except VoiceAuthorizationError:
        return 'Gemini Live is not configured.'
    prompt = (f"Answer the account owner's question about their Instagram chat with @{job['recipient']}. "
              "Use only the observed transcript. If the answer is not present, say you don't know. "
              "Be brief and do not claim a message was delivered just because it was submitted.\n"
              f"TRANSCRIPT:\n{transcript}\nQUESTION: {question}")
    model = os.getenv('GEMINI_LIVE_MODEL') or INSTAGRAM_LIVE_MODEL
    return asyncio.run(asyncio.wait_for(_generate_live_reply(client, model, prompt), timeout=45))


def bind_visible_target(target: str) -> None:
    if not re.fullmatch(r'[A-Fa-f0-9]{32}', target):
        raise ValueError('Invalid visible Instagram tab ID')
    VISIBLE_TARGET.write_text(target, encoding='ascii')


def open_visible() -> None:
    from vesper_os.communications.social_workspace import signed_in_chrome
    signed_in_chrome()
    if not VISIBLE_TARGET.is_file():
        raise RuntimeError('Open Instagram on screen first.')
    if not PYTHON.is_file():
        raise RuntimeError('The Instagram browser environment is missing.')
    subprocess.Popen([str(PYTHON), '-m', 'vesper_os.communications.instagram_browser', 'run-visible'],
                     cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


def activate(recipient: str, objective: str, *, authorized: bool = False, continuous: bool = False,
             visible: bool = False, expires_at: float | None = None) -> dict:
    recipient, objective = resolve_contact(recipient), objective.strip()
    if not authorized:
        raise PermissionError('Explicit authorization for this one Instagram contact and task is required')
    if not objective:
        raise ValueError('Specify one exact Instagram username and a task objective')
    if not PYTHON.is_file():
        raise RuntimeError('Upstream browser-use worker environment is missing')
    if not visible and not LOGIN_MARKER.exists():
        raise RuntimeError('First run: open the interactive Instagram login setup for the dedicated browser profile')
    existing = active_job('@' + recipient)
    if existing:
        if bool(existing['visible']) != visible:
            raise RuntimeError('Stop the Instagram auto-chat in the other browser mode first.')
        if not (continuous and objective != _ONE_SHOT_OBJECTIVE and existing['objective'] == _ONE_SHOT_OBJECTIVE):
            if expires_at is not None:
                with _db() as db:
                    db.execute("INSERT OR REPLACE INTO coverage_deadlines VALUES (?,?)", (existing['id'], expires_at))
            return existing
        # Upgrade an in-flight one-shot send without queuing a second send.
        with _db() as db:
            upgraded = db.execute(
                "UPDATE jobs SET objective=?,updated=? WHERE id=? AND objective=? AND status IN ('queued','visible_queued','running')",
                (objective, time.time(), existing['id'], _ONE_SHOT_OBJECTIVE),
            ).rowcount
        if upgraded:
            if expires_at is not None:
                with _db() as db:
                    db.execute("INSERT OR REPLACE INTO coverage_deadlines VALUES (?,?)", (existing['id'], expires_at))
            return status(existing['id'])[0]
        active = active_job('@' + recipient)
        if active:
            return active
    if visible:
        open_visible()
    job_id = uuid.uuid4().hex
    with _db() as db:
        previous = db.execute('SELECT last_seen FROM jobs WHERE recipient=? ORDER BY created DESC LIMIT 1', (recipient,)).fetchone()
        last_seen = previous[0] if previous else ''
        db.execute('INSERT INTO jobs(id,recipient,objective,status,progress,result,pid,created,updated,continuous,last_seen,visible) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                   (job_id, recipient, objective, 'visible_queued' if visible else 'queued', 'Queued', '', None,
                    time.time(), time.time(), int(continuous), last_seen, int(visible)))
        if expires_at is not None:
            db.execute("INSERT OR REPLACE INTO coverage_deadlines VALUES (?,?)", (job_id, expires_at))
    if not visible:
        _spawn(job_id)
    return status(job_id)[0]


def _spawn(job_id: str):
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    if status(job_id)[0]['continuous']:
        with _db() as db:
            db.execute("UPDATE jobs SET status='queued',progress='Waiting for hidden browser',pid=NULL,updated=? WHERE id=? AND status NOT IN ('cancelled','completed')",
                       (time.time(), job_id))
        try:
            subprocess.Popen([str(PYTHON), '-m', 'vesper_os.communications.instagram_browser', 'run-shared'],
                             cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, creationflags=flags)
        except OSError:
            _update(job_id, 'failed', 'Could not start the hidden Instagram worker')
            raise
        return
    process = subprocess.Popen([str(PYTHON), '-m', 'vesper_os.communications.instagram_browser', 'run', job_id], cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags)
    _update(job_id, 'running', 'Starting isolated Chromium worker', pid=process.pid)


def resume_interrupted() -> int:
    """Only invoked after an explicit activation; never auto-start at VESPER boot."""
    with _db() as db:
        try:
            import psutil
            for job_id, pid in db.execute("SELECT id,pid FROM jobs WHERE status='running'").fetchall():
                if not pid or not psutil.pid_exists(pid):
                    db.execute("UPDATE jobs SET status='interrupted',progress='Interrupted by restart',pid=NULL WHERE id=?", (job_id,))
        except ImportError:
            pass
        rows = db.execute("SELECT id FROM jobs WHERE status IN ('queued','interrupted','blocked_quota')").fetchall()
    for (job_id,) in rows:
        _spawn(job_id)
    return len(rows)


def resume_job(job_id: str) -> dict:
    with _db() as db:
        row = db.execute('SELECT status,continuous,visible FROM jobs WHERE id=?', (job_id,)).fetchone()
    if not row or not row[1] or row[0] not in {'failed', 'interrupted', 'blocked_quota'}:
        raise ValueError('Continuous task is not resumable')
    if row[2]:
        open_visible()
        with _db() as db:
            db.execute("UPDATE jobs SET status='visible_queued',progress='Queued',updated=? WHERE id=?",
                       (time.time(), job_id))
    else:
        _spawn(job_id)
    return status(job_id)[0]


def cancel(job_id: str) -> dict:
    with _db() as db:
        row = db.execute('SELECT pid,status FROM jobs WHERE id=?', (job_id,)).fetchone()
    if not row:
        raise ValueError('Task not found')
    pid, current = row
    _update(job_id, 'cancelled', 'Cancelled by user')
    with _db() as db:
        db.execute("UPDATE commands SET status=CASE WHEN status='sending' THEN 'unconfirmed' ELSE 'cancelled' END,updated=? WHERE job_id=? AND status IN ('queued','sending')",
                   (time.time(), job_id))
    if current == 'running' and pid:
        try:
            import psutil
            proc = psutil.Process(pid)
            args = proc.cmdline()
            if args[-3:] == ['vesper_os.communications.instagram_browser', 'run', job_id]:
                proc.terminate()
        except (ImportError, OSError):
            pass
    return status(job_id)[0]


async def _run(job_id: str):
    from browser_use import Agent, Browser, ChatGoogle
    from vesper_live_client import read_gemini_key
    key = read_gemini_key('tasks')
    row = status(job_id)
    if not row or row[0]['status'] == 'cancelled':
        return
    job = row[0]
    if job['continuous']:
        import asyncio
        failures = 0
        while coverage_active(job_id):
            try:
                await _run_continuous(job_id, job)
                return
            except Exception as exc:
                reason = str(exc).lower()
                with _db() as db:
                    db.execute("UPDATE commands SET status='unconfirmed',updated=? WHERE job_id=? AND status='sending'",
                               (time.time(), job_id))
                if any(flag in reason for flag in ('login challenge', 'captcha', 'restriction requires',
                                                  'recipient profile could not be verified')):
                    raise
                failures += 1
                delay = min(15 * (2 ** min(failures - 1, 3)), 120)
                _update(job_id, 'running', f'Instagram browser reconnecting after transient error; retry in {delay}s', pid=os.getpid())
                await asyncio.sleep(delay)
        return
    prompt = (f"Go to instagram.com. Work only with the exact account @{job['recipient']}. "
              "Confirm the profile username and the open chat recipient match before any message. "
              f"Authorized objective: {job['objective']}. "
              "Use only this one contact; no bulk or unsolicited outreach, no human impersonation. "
              "If login is needed, CAPTCHA, account restriction, or platform block appears, stop and report it; never bypass it. "
              "Read replies and ask only relevant follow-up questions for the objective. "
              "Return a concise project requirements summary when finished. Do not expose cookies, session tokens or passwords.")
    if job['continuous']:
        prompt += (" You are in an ongoing conversation with this one authorized contact. "
                   "Read the existing thread and wait for new replies, preserving context. "
                   "Be friendly with friends; use a professional and formal tone in formal chats. "
                   "Do not pretend to be the account owner; disclose that you are VESPER assisting them when appropriate. "
                   "Write each reply into the message composer one character at a time with a short natural pause between characters, "
                   "then verify the exact composed sentence and recipient before pressing Send once. "
                   "Never send repeated messages while waiting; only reply to a new incoming message or ask one relevant follow-up. "
                   "Keep going until cancelled, the stated objective is complete, or a challenge or restriction appears. "
                   "Give a final summary of the conversation and any project requirements.")
    context = job['result'][:4000] if job['continuous'] else ''
    while status(job_id) and status(job_id)[0]['status'] != 'cancelled':
        browser = Browser(kind='chromium', headless=True, user_data_dir=PROFILE, allowed_domains=['instagram.com', '*.instagram.com'])
        try:
            _update(job_id, 'running', 'Browser Use agent working in headless Chromium', result=context, pid=os.getpid())
            task = prompt + (f' Previous conversation summary: {context}' if context else '')
            agent = Agent(task=task, llm=ChatGoogle(model=INSTAGRAM_MODEL, api_key=key), browser=browser)
            history = await agent.run(max_steps=200 if job['continuous'] else 40, timeout=3600 if job['continuous'] else 1200)
            if status(job_id)[0]['status'] == 'cancelled':
                return
            final = history.final_result()
            if not final:
                errors = ' '.join(str(item) for item in history.errors()).lower()
                if 'modelratelimiterror' in errors or 'resource_exhausted' in errors or 'quota' in errors:
                    _update(job_id, 'blocked_quota', 'Gemini returned HTTP 429 quota/rate limit; no send confirmed')
                else:
                    _update(job_id, 'failed', f'Browser Use stopped without a final result; step errors: {len(history.errors())}')
                return
            context = str(final)[:4000]
            if not job['continuous']:
                _update(job_id, 'completed', 'Final summary ready', context)
                return
            _update(job_id, 'running', 'Waiting for the next reply', result=context, pid=os.getpid())
        finally:
            await browser.stop()
        await __import__('asyncio').sleep(15)


_THREAD_MESSAGES = "JSON.stringify(Array.from(root.querySelectorAll('[aria-label^=\"Reply to message from \"]')).map(e=>{let p=e;for(let i=0;i<8&&p;i++)p=p.parentElement;return {sender:e.getAttribute('aria-label').slice(22),text:(p?.innerText||'').trim()}}).filter(x=>x.text).slice(-16))"


def _thread_root(recipient):
    return rf"""(() => {{
      const editors = [...document.querySelectorAll('[contenteditable=true][role=textbox]')]
        .filter(e=>e.getClientRects().length);
      for (const editor of editors) {{
        for (let root=editor.parentElement; root && root !== document.body; root=root.parentElement) {{
          if (root.querySelector('a[href="/{recipient}/"]') &&
              [...root.querySelectorAll('input[type=file]')].some(el => /image\/|\.(?:png|jpe?g)\b/i.test(el.accept))) return root;
        }}
      }}
      return /^\/direct\/t\/[^/]+/.test(location.pathname) && editors.length === 1
        ? (document.querySelector('main') || document.body) : null;
    }})()"""



async def _open_verified_thread(recipient, session, evaluate, in_thread):
    import asyncio

    for _ in range(24):
        profile = await evaluate(session, rf"""(() => {{
          const text = document.body?.innerText || '';
          return {{
            login: location.pathname.startsWith('/accounts/login') ||
              !!document.querySelector('input[name=username],input[name=password]'),
            verified: location.pathname.toLowerCase().replace(/\/$/,'') === '/{recipient}' &&
              [...document.querySelectorAll('header h1,header h2,header a')]
                .some(e => e.textContent.trim().toLowerCase().replace(/^@/,'') === '{recipient}'),
            unavailable: /page isn.t available|page not found|link you followed may be broken|user not found/i.test(text),
          }};
        }})()""")
        if profile and profile['login']:
            raise RuntimeError('Instagram login challenge requires user attention')
        if profile and profile['verified']:
            break
        if profile and profile['unavailable']:
            raise RuntimeError(f'Instagram says @{recipient} is unavailable to this account')
        await asyncio.sleep(.5)
    else:
        raise RuntimeError('Recipient profile could not be verified or Instagram redirected the session')
    for _ in range(24):
        opened = await evaluate(session, """(() => {
          const button = [...document.querySelectorAll('button,[role=button]')].find(e =>
            e.getClientRects().length && !e.disabled && e.getAttribute('aria-disabled') !== 'true' &&
            [e.innerText?.trim(), e.getAttribute('aria-label')].includes('Message'));
          if (!button) return false;
          button.click();
          return true;
        })()""")
        if opened:
            break
        await asyncio.sleep(.5)
    else:
        raise RuntimeError('Recipient Message action unavailable')
    for _ in range(24):
        if await in_thread(session, "true"):
            break
        await asyncio.sleep(.5)
    else:
        raise RuntimeError('Instagram did not open a verified Direct thread')


def coverage_active(job_id):
    with _db() as db:
        row = db.execute("SELECT status FROM jobs WHERE id=?", (job_id,)).fetchone()
        deadline = db.execute("SELECT expires FROM coverage_deadlines WHERE job_id=?", (job_id,)).fetchone()
    return bool(row and row[0] == 'running' and (not deadline or deadline[0] > time.time()))


def _complete_expired_coverage(job_id):
    now = time.time()
    with _db() as db:
        updated = db.execute(
            "UPDATE jobs SET status='completed', progress='Coverage time ended', pid=NULL, updated=? "
            "WHERE id=? AND status IN ('queued','running') "
            "AND EXISTS (SELECT 1 FROM coverage_deadlines WHERE job_id=? AND expires<=?)",
            (now, job_id, job_id, now),
        ).rowcount
        if updated:
            db.execute("UPDATE commands SET status='cancelled',updated=? WHERE job_id=? AND status='queued'",
                       (now, job_id))
            db.execute("UPDATE commands SET status='unconfirmed',updated=? WHERE job_id=? AND status='sending'",
                       (now, job_id))
    return bool(updated)


async def _run_continuous(job_id: str, job: dict, browser=None, cdp_lock=None):
    """Read the verified one-to-one thread and type one character at a time."""
    import asyncio
    from browser_use import Browser
    from vesper_live_client import create_live_client

    recipient = job['recipient']
    owns_browser = browser is None
    if owns_browser:
        browser = Browser(kind='chromium', headless=True, user_data_dir=PROFILE, allowed_domains=['instagram.com', '*.instagram.com'])
    cdp_lock = cdp_lock or asyncio.Lock()
    client = create_live_client('tasks')
    live_model = os.getenv('GEMINI_LIVE_MODEL') or INSTAGRAM_LIVE_MODEL

    async def cdp(method, session=None, **kwargs):
        async with cdp_lock:
            return await asyncio.to_thread(lambda: browser._cdp()(method, session_id=session, **kwargs))

    async def evaluate(session, expression):
        result = await cdp('Runtime.evaluate', session, expression=expression, returnByValue=True)
        if result.get('exceptionDetails'):
            raise RuntimeError('Instagram page inspection failed')
        return result['result'].get('value')

    thread_root = _thread_root(recipient)

    async def in_thread(session, expression):
        return await evaluate(session, f"(() => {{const root={thread_root}; return root ? ({expression}) : null}})()")

    async def send_in_verified_thread(session, reply: str):
        await asyncio.sleep(3)
        if not coverage_active(job_id):
            _complete_expired_coverage(job_id)
            return False
        focus = await in_thread(session, "(()=>{const e=root.querySelector('[contenteditable=true][role=textbox]');if(!e||e.innerText.trim())return false;e.focus();return true})()")
        if not focus:
            raise RuntimeError('Instagram message composer unavailable')
        await cdp('Input.insertText', session, text=reply)
        composed = await in_thread(session, "root.querySelector('[contenteditable=true][role=textbox]')?.innerText")
        if not composed or composed.strip() != reply:
            raise RuntimeError('Composed reply did not match requested text')
        if not coverage_active(job_id):
            _complete_expired_coverage(job_id)
            return False
        await cdp('Input.dispatchKeyEvent', session, type='keyDown', key='Enter', code='Enter', windowsVirtualKeyCode=13, nativeVirtualKeyCode=13)
        await cdp('Input.dispatchKeyEvent', session, type='keyUp', key='Enter', code='Enter', windowsVirtualKeyCode=13, nativeVirtualKeyCode=13)
        await asyncio.sleep(2)
        remaining = await in_thread(session, "root.querySelector('[contenteditable=true][role=textbox]')?.innerText")
        if remaining is None or remaining.strip():
            raise RuntimeError('Instagram did not clear the message composer; send unconfirmed')
        return True

    async def send_image(session, image: str):
        message_images = """[...root.querySelectorAll('[aria-label^="Reply to message from "]')]
          .map(e => { let row=e; for(let i=0;i<8&&row;i++) row=row.parentElement;
            return [...(row?.querySelectorAll('img')||[])].map(x=>x.src).join('|');
          }).filter(Boolean)"""
        before = set(await in_thread(session, message_images) or ())
        attachment = await cdp('Runtime.evaluate', session, expression=(
            f"""(() => {{const root={thread_root}; return root && """
            r"""[...root.querySelectorAll('input[type=file]')].find(el => /image\/|\.(?:png|jpe?g)\b/i.test(el.accept))})()"""
        ))
        object_id = attachment.get('result', {}).get('objectId')
        if not object_id:
            raise RuntimeError('Instagram image upload control unavailable')
        await cdp('DOM.setFileInputFiles', session, objectId=object_id, files=[image])
        clicked = False
        for _ in range(16):
            if set(await in_thread(session, message_images) or ()) - before:
                return
            if not clicked:
                clicked = bool(await in_thread(session, """(() => {
                  const send = [...root.querySelectorAll('button,[role=button]')]
                    .find(el => el.getClientRects().length &&
                      [el.textContent.trim(),el.getAttribute('aria-label')].includes('Send'));
                  if (!send) return false;
                  send.click(); return true;
                })()"""))
            await asyncio.sleep(.5)
        raise RuntimeError('Instagram image send unconfirmed; check the recipient thread before retrying')

    target = None
    try:
        if owns_browser:
            await browser.start()
        if job.get('visible'):
            target = VISIBLE_TARGET.read_text(encoding='ascii').strip()
        else:
            target = (await cdp('Target.createTarget', url=f'https://www.instagram.com/{recipient}/'))['targetId']
        session = (await cdp('Target.attachToTarget', targetId=target, flatten=True))['sessionId']
        if job.get('visible'):
            await cdp('Page.navigate', session, url=f'https://www.instagram.com/{recipient}/')
        await _open_verified_thread(recipient, session, evaluate, in_thread)
        thread_path = await evaluate(session, "location.pathname")
        _update(job_id, 'running', 'Verified recipient; waiting for new Instagram replies', pid=os.getpid())
        first_scan = True
        while status(job_id) and status(job_id)[0]['status'] == 'running':
            if await evaluate(session, "location.pathname") != thread_path or not await in_thread(session, "true"):
                raise RuntimeError('Instagram left the verified thread')
            if await evaluate(session, "!!document.querySelector('input[name=username],input[name=password]') || /captcha|challenge_required|account restricted/i.test(document.body.innerText)"):
                raise RuntimeError('Instagram challenge or restriction requires user attention')
            # Instagram's reply controls identify the sender for each bubble.
            messages = json.loads(await in_thread(session, _THREAD_MESSAGES) or '[]')
            incoming = next((m for m in reversed(messages) if m['sender'].lower() == recipient.lower()), None)
            if first_scan:
                first_scan = False
                if incoming:
                    fingerprint = hashlib.sha256((incoming['sender'] + '\0' + incoming['text']).encode()).hexdigest()
                    with _db() as db:
                        db.execute("UPDATE jobs SET last_seen=? WHERE id=? AND last_seen=''", (fingerprint, job_id))
            transcript = '\n'.join(f"{m['sender']}: {m['text']}" for m in messages[-10:])
            with _db() as db:
                manual_only = db.execute('SELECT objective FROM jobs WHERE id=?', (job_id,)).fetchone()[0] == _ONE_SHOT_OBJECTIVE
                db.execute('UPDATE jobs SET transcript=? WHERE id=? AND transcript<>?', (transcript[:8000], job_id, transcript[:8000]))
                command = db.execute("SELECT id,message,image_path FROM commands WHERE job_id=? AND status='queued' ORDER BY created LIMIT 1", (job_id,)).fetchone()
            if command:
                command_id, requested_text, image = command
                with _db() as db:
                    db.execute("UPDATE commands SET status='sending',updated=? WHERE id=?", (time.time(), command_id))
                _update(job_id, 'running', 'Typing requested message to verified contact', pid=os.getpid())
                if image:
                    await send_image(session, image)
                if requested_text and not await send_in_verified_thread(session, requested_text):
                    return
                with _db() as db:
                    db.execute("UPDATE commands SET status='sent',updated=? WHERE id=?", (time.time(), command_id))
                _update(job_id, 'running', 'Requested message sent; waiting for next message',
                        result='Requested message sent to verified contact', pid=os.getpid())
                if manual_only and _update(job_id, 'completed', 'Requested Instagram DM sent', one_shot_only=True):
                    return
                await asyncio.sleep(10)
                continue
            if incoming and not manual_only:
                fingerprint = hashlib.sha256((incoming['sender'] + '\0' + incoming['text']).encode()).hexdigest()
                with _db() as db:
                    previous = db.execute('SELECT last_seen FROM jobs WHERE id=?', (job_id,)).fetchone()[0]
                if fingerprint != previous:
                    _update(job_id, 'running', 'New incoming message detected; generating Gemini Live reply', pid=os.getpid())
                    if re.search(r'\b(project|deadline|budget|requirements?|meeting|payment|price|date|time|file|kal|kab|paisa|urgent|important)\b', incoming['text'], re.I):
                        with _db() as db:
                            db.execute('UPDATE jobs SET important_note=?,important_announced=0 WHERE id=?',
                                       (f"Instagram @{recipient} ka important update: {incoming['text'][:180]}", job_id))
                    prompt = (f"You are VESPER, an AI assistant helping the account owner chat with @{recipient}. "
                              "Reply to the newest incoming message in the conversation below. Be friendly with friends and formal in formal chats. "
                              "Do not claim to be the human account owner. Reply naturally in the chat's language. "
                              "Return only one short message, without quotes or commentary.\n" + transcript)
                    reply = None
                    for attempt in range(3):
                        try:
                            reply = await asyncio.wait_for(
                                _generate_live_reply(client, live_model, prompt), timeout=45)
                            break
                        except Exception as exc:
                            code = getattr(exc, 'code', None)
                            if code == 429:
                                _update(job_id, 'running', 'Gemini Live quota/rate limit (HTTP 429); reply not sent; retrying in 2 minutes', pid=os.getpid())
                                await asyncio.sleep(120)
                                break
                            if code is not None and code not in {500, 502, 503, 504}:
                                raise
                            if attempt == 2:
                                detail = 'Gemini Live unavailable (HTTP 503); waiting to retry' if code == 503 else 'Gemini Live temporarily unavailable; waiting to retry'
                                _update(job_id, 'running', detail, pid=os.getpid())
                                await asyncio.sleep(30)
                                break
                            _update(job_id, 'running', f'Gemini Live reply retry {attempt + 1}/2', pid=os.getpid())
                            await asyncio.sleep(2 ** attempt)
                    if reply is None:
                        continue
                    reply = reply.strip()[:500]
                    if not reply:
                        raise RuntimeError('Gemini returned an empty reply')
                    # Mark before sending so a crash cannot duplicate a possibly delivered DM.
                    with _db() as db:
                        db.execute('UPDATE jobs SET last_seen=?,progress=?,updated=? WHERE id=?', (fingerprint, 'Typing reply to verified contact', time.time(), job_id))
                    if not await send_in_verified_thread(session, reply):
                        return
                    _update(job_id, 'running', 'Reply sent; waiting for next message', result='Latest reply sent to verified contact', pid=os.getpid())
            await asyncio.sleep(10)
    finally:
        _complete_expired_coverage(job_id)
        if owns_browser:
            await browser.stop()
        elif target and not job.get('visible'):
            try:
                await cdp('Target.closeTarget', targetId=target)
            except Exception:
                pass


def _take_profile_lease(stream):
    """Serialize all workers that would otherwise open the same profile."""
    try:
        if os.name == 'nt':
            import msvcrt
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


async def _run_shared_tab(job, browser, cdp_lock):
    import asyncio
    from vesper_live_client import VoiceAuthorizationError

    job_id = job['id']
    failures = 0
    while status(job_id)[0]['status'] == 'running':
        try:
            await _run_continuous(job_id, job, browser, cdp_lock)
            return
        except Exception as exc:
            with _db() as db:
                db.execute("UPDATE commands SET status='unconfirmed',updated=? WHERE job_id=? AND status='sending'",
                           (time.time(), job_id))
            if status(job_id)[0]['status'] != 'running':
                return
            reason = str(exc).lower()
            terminal = ('login challenge', 'restriction requires', 'recipient profile could not be verified',
                        'recipient message action unavailable', 'did not open a verified direct thread',
                        'is unavailable to this account')
            if isinstance(exc, VoiceAuthorizationError) or any(flag in reason for flag in terminal):
                _update(job_id, 'failed', str(exc))
                return
            failures += 1
            delay = min(5 * 2 ** min(failures - 1, 4), 60)
            detail = str(exc) if type(exc) is RuntimeError and str(exc).startswith('Instagram ') else type(exc).__name__
            if detail == 'RuntimeError':
                detail = 'browser command failed'
            _update(job_id, 'running', f'Instagram reconnecting in {delay}s ({detail})', pid=os.getpid())
            await asyncio.sleep(delay)


async def _run_shared(visible: bool = False):
    import asyncio

    STATE.parent.mkdir(parents=True, exist_ok=True)
    lock_path = STATE.with_suffix('.visible.lock' if visible else '.worker.lock')
    with lock_path.open('a+b') as lease:
        if lease.tell() == 0:
            lease.write(b'0')
            lease.flush()
        for _ in range(54 if visible else 30):
            if _take_profile_lease(lease):
                break
            with _db() as db:
                pending = db.execute("SELECT 1 FROM jobs WHERE continuous=1 AND visible=0 AND status='queued' LIMIT 1").fetchone()
            if not (visible or pending):
                return
            await asyncio.sleep(.5)
        else:
            return
        from browser_use import Browser
        if visible:
            from vesper_os.communications.social_workspace import signed_in_chrome
            _, endpoint = signed_in_chrome()
            browser = Browser(cdp_url=endpoint, allowed_domains=['instagram.com', '*.instagram.com'])
        else:
            browser = Browser(kind='chromium', headless=True, user_data_dir=PROFILE,
                              allowed_domains=['instagram.com', '*.instagram.com'])
        cdp_lock = asyncio.Lock()
        tasks = {}
        idle_since = None
        queued_status = 'visible_queued' if visible else 'queued'
        try:
            await browser.start()
            while True:
                if visible:
                    target = VISIBLE_TARGET.read_text(encoding='ascii').strip()
                    pages = await asyncio.to_thread(browser._cdp(), 'Target.getTargets')
                    if not any(page['targetId'] == target for page in pages['targetInfos']):
                        break
                with _db() as db:
                    queued = db.execute("SELECT id FROM jobs WHERE continuous=1 AND visible=? AND status=? ORDER BY created", (int(visible), queued_status)).fetchall()
                    running = {row[0] for row in db.execute("SELECT id FROM jobs WHERE status='running' AND pid=?", (os.getpid(),))}
                for job_id, task in list(tasks.items()):
                    if job_id not in running and not task.cancelling():
                        task.cancel()
                    if task.done():
                        await asyncio.gather(task, return_exceptions=True)
                        tasks.pop(job_id)
                for (job_id,) in queued:
                    if _complete_expired_coverage(job_id) or job_id in tasks:
                        continue
                    with _db() as db:
                        updated = db.execute("UPDATE jobs SET status='running',progress='Opening a verified chat tab',pid=?,updated=? WHERE id=? AND status=?",
                                             (os.getpid(), time.time(), job_id, queued_status)).rowcount
                    if updated:
                        job = status(job_id)[0]
                        tasks[job_id] = asyncio.create_task(_run_shared_tab(job, browser, cdp_lock))
                if tasks or queued:
                    idle_since = None
                elif idle_since is None:
                    idle_since = time.monotonic()
                elif time.monotonic() - idle_since >= 10:
                    return
                await asyncio.sleep(.4)
        except Exception:
            with _db() as db:
                db.execute("UPDATE jobs SET status='failed',progress='Instagram browser could not start',pid=NULL WHERE continuous=1 AND visible=? AND status=?", (int(visible), queued_status))
        finally:
            for task in tasks.values():
                task.cancel()
            await asyncio.gather(*tasks.values(), return_exceptions=True)
            await browser.stop()
            if visible:
                with _db() as db:
                    db.execute("UPDATE jobs SET status='interrupted',progress='Visible Instagram window closed',pid=NULL WHERE visible=1 AND (status='visible_queued' OR (status='running' AND pid=?))", (os.getpid(),))


async def _login():
    from browser_use import Browser
    browser = Browser(kind='chromium', headless=False, user_data_dir=PROFILE, allowed_domains=['instagram.com', '*.instagram.com'])
    try:
        await browser.start()
        # Upstream Browser starts on about:blank; open the login page through
        # its attached Chrome DevTools connection before handing control over.
        await __import__('asyncio').to_thread(lambda: browser._cdp()('Target.createTarget', url='https://www.instagram.com/'))
        print('Instagram login page is open. Log in with your test account, then press Enter here after login succeeds.')
        input()
        LOGIN_MARKER.touch()
    finally:
        await browser.stop()


async def _mobile_login():
    import asyncio
    from browser_use import Browser

    with STATE.with_suffix('.worker.lock').open('a+b') as lease:
        if not _take_profile_lease(lease):
            return
        from vesper_os.communications.mobile_social_controls import authorized_until
        previous_authorization = authorized_until("instagram")
        browser = Browser(kind='chromium', headless=False, user_data_dir=PROFILE,
                          allowed_domains=['instagram.com', '*.instagram.com'])
        try:
            await browser.start()
            await asyncio.to_thread(lambda: browser._cdp()(
                'Target.createTarget', url='https://www.instagram.com/accounts/login/'))
            for _ in range(150):
                await asyncio.sleep(2)
                if authorized_until('instagram') > previous_authorization or not (PROFILE / 'DevToolsActivePort').exists():
                    break
        finally:
            await browser.stop()


_INBOX_ROWS = r"""(() => {
  const region = document.querySelector('main') || document;
  const rows = [...region.querySelectorAll('[role=button][tabindex]:not([aria-haspopup]),a[href^="/direct/t/"]')]
    .filter(row => row.getClientRects().length && row.querySelector('img'));
  return rows.flatMap(row => {
    const parts = row.innerText.split('\n').map(text => text.trim()).filter(Boolean);
    if (parts.length < 3) return [];
    const [contact, preview] = parts;
    const marker = [...row.querySelectorAll('[aria-label],[title]')].some(el =>
      /\bunread\b/i.test(el.getAttribute('aria-label') || el.title || ''));
    const name = [...row.querySelectorAll('span')].find(el =>
      !el.children.length && el.innerText.trim() === contact);
    const bold = name && +getComputedStyle(name).fontWeight >= 600;
    const profile = [...row.querySelectorAll('a[href]')].map(a => a.getAttribute('href'))
      .find(href => /^\/[a-z\d._]{1,30}\/$/i.test(href));
    return [{row, data: {contact, preview, unread: Boolean(marker || bold),
                        handle: profile ? profile.slice(1, -1) : ''}}];
  }).slice(0, 25);
})()"""


async def _read_inbox_tab(cdp, recipient: str, mode: str, snapshot: dict):
    import asyncio

    url = ('https://www.instagram.com/' + recipient + '/'
           if recipient and mode in {'latest', 'history'} else 'https://www.instagram.com/direct/inbox/')
    target = (await cdp('Target.createTarget', url=url, background=True))['targetId']
    try:
        session = (await cdp('Target.attachToTarget', targetId=target, flatten=True))['sessionId']

        async def evaluate(session, expression):
            result = await cdp('Runtime.evaluate', session, expression=expression, returnByValue=True)
            if result.get('exceptionDetails'):
                raise RuntimeError('Instagram inbox inspection failed.')
            return result['result'].get('value')

        if recipient and mode in {'latest', 'history'}:
            root = _thread_root(recipient)

            async def in_thread(session, expression):
                return await evaluate(session, f"(() => {{const root={root}; return root ? ({expression}) : null}})()")

            await _open_verified_thread(recipient, session, evaluate, in_thread)
            if mode == 'history':
                limit = max(1, min(int(snapshot.get('limit', 20)), 100))
                older = max(0, min(int(snapshot.get('older', 0)), 300))
                collected = []
                seen = set()
                for _ in range(24):
                    rows = json.loads(await in_thread(session, _THREAD_MESSAGES) or '[]')
                    unique = []
                    for row in rows:
                        key = (row['sender'], row['text'])
                        if key not in seen:
                            seen.add(key)
                            unique.append(row)
                    collected = unique + collected
                    if len(collected) >= older + limit:
                        break
                    moved = await in_thread(session, """(() => {
                       const anchor = root.querySelector('[aria-label^="Reply to message from "]');
                       for (let pane=anchor?.parentElement; pane && root.contains(pane); pane=pane.parentElement) {
                         if (pane.scrollHeight <= pane.clientHeight + 20) continue;
                         pane.scrollTop -= pane.clientHeight * 0.8;
                         return true;
                       }
                       return false;
                    })()""")
                    if not moved:
                        break
                    await asyncio.sleep(.45)
                end = max(0, len(collected) - older)
                return collected[max(0, end-limit):end]
            for _ in range(8):
                messages = json.loads(await in_thread(session, _THREAD_MESSAGES) or '[]')
                incoming = next((row for row in reversed(messages)
                                 if row['sender'].casefold() == recipient.casefold()), None)
                if incoming:
                    return [{'contact': recipient, 'handle': recipient, 'preview': incoming['text']}]
                await asyncio.sleep(.35)
            return []

        for _ in range(20):
            if await evaluate(session, "location.pathname.includes('/accounts/login') || "
                                       "!!document.querySelector('input[name=username],input[name=password]')"):
                raise RuntimeError('Instagram hidden browser requires login.')
            if await evaluate(session, "location.pathname === '/direct/inbox/' && "
                                       "!!document.querySelector('[aria-label=\"New message\"], [role=tablist]')"):
                break
            await asyncio.sleep(.5)
        else:
            raise RuntimeError('Instagram did not load the inbox.')

        if mode == 'session':
            return [{'ready': True}]
        await asyncio.sleep(1)
        async def inspect_rows():
            if mode != 'identify':
                return await evaluate(session, f'{_INBOX_ROWS}.map(item => item.data)') or []
            expected = json.dumps(snapshot)
            match = await evaluate(session, f"""(() => {{
                const snapshot = {expected};
                const matches = {_INBOX_ROWS}.filter(item =>
                    item.data.contact === snapshot.contact && item.data.preview === snapshot.preview);
                if (matches.length !== 1) return matches.length ? 'ambiguous' : '';
                matches[0].row.click();
                return 'opened';
            }})()""")
            if match == 'ambiguous':
                raise RuntimeError('Multiple Instagram chats match the inbox preview. Use the exact nickname.')
            return match

        async def verify_opened_handle():
            for _ in range(20):
                handle = await evaluate(session, r"""(() => {
                    if (!/^\/direct\/t\/[^/]+/.test(location.pathname)) return '';
                    const wanted = __DISPLAY_NAME__;
                    const editor = document.querySelector('[contenteditable=true][role=textbox]');
                    for (let root=editor?.parentElement; root && root.tagName !== 'BODY'; root=root.parentElement) {
                        const links = [...root.querySelectorAll('a[href]')]
                            .filter(a => (a.closest('header,[role=banner]') ||
                                         (a.querySelector('[role=heading],h1,h2,h3') &&
                                          a.innerText.trim().split('\n')[0] === wanted)) &&
                                         !a.closest('[role=row],[data-message-id]'))
                            .map(a => a.getAttribute('href'))
                            .filter(href => /^\/[a-z\d._]{1,30}\/$/i.test(href));
                        const handles = [...new Set(links.map(href => href.slice(1, -1).toLowerCase()))];
                        if (handles.length === 1) return handles[0];
                        if (handles.length > 1) return '';
                    }
                    return '';
                })()""".replace('__DISPLAY_NAME__', json.dumps(snapshot.get('contact', ''))))
                if handle:
                    return [{'handle': _username(handle)}]
                await asyncio.sleep(.4)
            raise RuntimeError('Instagram did not expose a verified profile for that chat. Use the exact nickname.')

        rows = await inspect_rows()
        if mode == 'identify' and rows == 'opened':
            return await verify_opened_handle()
        # Professional accounts can have a separate General inbox.
        if await evaluate(session, """(() => {
            const tab = [...document.querySelectorAll('[role=tab]')]
              .find(el => el.innerText.trim() === 'General');
            if (!tab) return false;
            tab.click(); return true;
        })()"""):
            await asyncio.sleep(1)
            general = await inspect_rows()
            if mode == 'identify' and general == 'opened':
                return await verify_opened_handle()
            if mode != 'identify':
                rows.extend(general)
        if mode == 'identify':
            raise RuntimeError('That Instagram preview changed. Check the inbox again or name the recipient.')
        selected = [row for row in rows if mode != 'unread' or row['unread']]
        if recipient:
            selected = [row for row in selected if row['handle'].casefold() == recipient.casefold()]
        return selected[:10]
    finally:
        await cdp('Target.closeTarget', targetId=target)


async def _read_inbox(recipient: str, mode: str, snapshot: dict):
    import asyncio
    from websockets.asyncio.client import connect

    port_file = PROFILE / 'DevToolsActivePort'
    try:
        port, endpoint, *_ = port_file.read_text().splitlines()
        if not re.fullmatch(r'/devtools/browser/[a-f0-9-]+', endpoint):
            raise ValueError('invalid local Chrome endpoint')
        socket = await connect(f'ws://127.0.0.1:{int(port)}{endpoint}', open_timeout=2, proxy=None)
    except (OSError, TimeoutError, ValueError):
        socket = None
    if socket is not None:
        try:
            message_id = 0

            async def cdp(method, session=None, **params):
                nonlocal message_id
                message_id += 1
                request = {'id': message_id, 'method': method, 'params': params}
                if session:
                    request['sessionId'] = session
                await socket.send(json.dumps(request))
                while True:
                    response = json.loads(await asyncio.wait_for(socket.recv(), 5))
                    if response.get('id') == message_id:
                        if 'error' in response:
                            raise RuntimeError('Instagram browser could not inspect the inbox.')
                        return response.get('result', {})

            return await _read_inbox_tab(cdp, recipient, mode, snapshot)
        finally:
            await socket.close()

    from browser_use import Browser
    STATE.parent.mkdir(parents=True, exist_ok=True)
    PROFILE.mkdir(parents=True, exist_ok=True)
    with STATE.with_suffix('.worker.lock').open('a+b') as lease:
        if not _take_profile_lease(lease):
            raise RuntimeError('Instagram hidden browser is starting. Try the inbox again shortly.')
        browser = Browser(kind='chromium', headless=True, user_data_dir=PROFILE, allowed_domains=['instagram.com', '*.instagram.com'])
        try:
            await browser.start()

            async def cdp(method, session=None, **params):
                return await asyncio.to_thread(lambda: browser._cdp()(method, session_id=session, **params))

            return await _read_inbox_tab(cdp, recipient, mode, snapshot)
        finally:
            await browser.stop()


if __name__ == '__main__':
    import asyncio
    action = sys.argv[1]
    if action == 'login':
        asyncio.run(_login())
    elif action == 'mobile-login':
        asyncio.run(_mobile_login())
    elif action == 'inbox':
        try:
            recipient = _username(sys.argv[2]) if sys.argv[2] else ''
            payload = {'messages': asyncio.run(_read_inbox(recipient, sys.argv[3], json.load(sys.stdin)))}
        except RuntimeError as exc:
            payload = {'error': str(exc)}
        except Exception:
            payload = {'error': 'The hidden Instagram inbox could not be read.'}
        print(json.dumps(payload, ensure_ascii=True))
    elif action == 'run-shared':
        asyncio.run(_run_shared())
    elif action == 'run-visible':
        asyncio.run(_run_shared(visible=True))
    elif action == 'run':
        try:
            rows = status(sys.argv[2])
            if rows and rows[0]['continuous']:
                with _db() as db:
                    db.execute("UPDATE jobs SET status='queued',progress='Waiting for hidden browser',pid=NULL WHERE id=? AND status IN ('queued','running')",
                               (sys.argv[2],))
                asyncio.run(_run_shared())
            else:
                asyncio.run(_run(sys.argv[2]))
        except Exception as exc:
            # Never persist exception text; upstream errors can contain URLs or cookies.
            if status(sys.argv[2]) and status(sys.argv[2])[0]['status'] != 'cancelled':
                _update(sys.argv[2], 'failed', f'Worker stopped: {type(exc).__name__}')

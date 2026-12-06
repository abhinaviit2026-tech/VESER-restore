"""Local-only Gemini Live bridge. No API key or recordings are exposed to browser."""
import asyncio, getpass, json, os, webbrowser
from pathlib import Path
from aiohttp import web, ClientSession, WSMsgType, ClientTimeout
ROOT = Path(__file__).resolve().parent
URL = 'wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent'
MODEL = os.getenv('GEMINI_MODEL', 'gemini-3.8-live').removeprefix('models/')
PORT = int(os.getenv('SAARTHI_PORT', '8767'))
LOCAL_URL = f'http://127.0.0.1:{PORT}'
VOICES = {'Charon','Orus','Algenib','Iapetus','Rasalgethi','Schedar','Enceladus','Alnilam','Algieba','Achird'}
KEY = ''

def safe_reason(value):
    import re
    value = str(value or '').replace(KEY, '[redacted]') if KEY else str(value or '')
    return re.sub(r'(?i)(key=)[^&\s]+', r'\1[redacted]', value)[:1000]

def read_key():
    # Local file is the only credential source. No inherited Windows variables.
    key_file = ROOT / '.gemini-key'
    if not key_file.is_file():
        raise SystemExit('Missing .gemini-key. Run SET_KEY.bat first.')
    key = key_file.read_text(encoding='utf-8-sig').strip()
    if not key or any(c.isspace() for c in key) or len(key)<20:
        raise SystemExit('Invalid key file format. Run SET_KEY.bat and paste only the API key.')
    print('Key source: .gemini-key (environment variables ignored)', flush=True)
    print('Using key ending in: '+key[-4:], flush=True)
    return key

def setup_payload(voice='Charon'):
    return {'setup':{'model':'models/'+MODEL,'generationConfig':{'responseModalities':['AUDIO'],'speechConfig':{'voiceConfig':{'prebuiltVoiceConfig':{'voiceName':voice}}}},'systemInstruction':{'parts':[{'text':PROMPT}]},'inputAudioTranscription':{},'outputAudioTranscription':{}}}

PROMPT = (ROOT/'system_prompt.txt').read_text(encoding='utf-8')
async def index(request): return web.FileResponse(ROOT/'index.html')
async def js(request): return web.FileResponse(ROOT/request.match_info['name'])
async def bridge(request):
    origin = request.headers.get('Origin','')
    if origin not in (LOCAL_URL, f'http://localhost:{PORT}'):
        raise web.HTTPForbidden(text='Local application only')
    ws = web.WebSocketResponse(max_msg_size=2_000_000, heartbeat=30)
    await ws.prepare(request)
    tasks=[]
    async def report(message):
        if not ws.closed: await ws.send_json({'localError':message})
    try:
        first=await ws.receive(timeout=15)
        if first.type!=WSMsgType.TEXT: return ws
        start=json.loads(first.data); voice=start.get('voice','Charon')
        if voice not in VOICES: voice='Charon'
        async with ClientSession(timeout=ClientTimeout(total=None, connect=20)) as client:
            async with client.ws_connect(URL, params={'key':KEY}, max_msg_size=8_000_000, heartbeat=25) as upstream:
                await upstream.send_json(setup_payload(voice))
                established = False
                async def to_google():
                    async for msg in ws:
                        if msg.type!=WSMsgType.TEXT: break
                        data=json.loads(msg.data)
                        if set(data)=={'realtimeInput'} and isinstance(data['realtimeInput'],dict):
                            await upstream.send_json(data)
                async def from_google():
                    nonlocal established
                    reason = ''
                    while True:
                        msg = await upstream.receive()
                        if msg.type in (WSMsgType.TEXT, WSMsgType.BINARY):
                            raw = msg.data if msg.type == WSMsgType.TEXT else msg.data.decode('utf-8')
                            payload = json.loads(raw)
                            if 'setupComplete' in payload: established = True; print('[Live] Setup accepted.', flush=True)
                            if 'error' in payload:
                                await report(safe_reason(payload['error'].get('message','API error')))
                                return
                            await ws.send_str(raw)
                        elif msg.type == WSMsgType.CLOSE:
                            reason = safe_reason(msg.extra)
                            break
                        elif msg.type in (WSMsgType.CLOSING, WSMsgType.CLOSED, WSMsgType.ERROR):
                            break
                    if not ws.closed:
                        stage = 'during conversation' if established else 'during setup'
                        detail = f'Gemini closed ({upstream.close_code or "unknown"}, {stage}): {reason or "No close reason supplied by Google"}'
                        print('[Live] '+detail, flush=True)
                        await report(detail)
                tasks=[asyncio.create_task(to_google()),asyncio.create_task(from_google())]
                done,pending=await asyncio.wait(tasks,return_when=asyncio.FIRST_COMPLETED)
                for t in done: t.result()
    except Exception as exc:
        # Never include request URLs, which may contain the API key.
        code=getattr(exc,'status',None)
        await report(f'Live connection failed ({code or type(exc).__name__}). Check API key, model access, quota and internet.')
    finally:
        for t in tasks: t.cancel()
        if tasks: await asyncio.gather(*tasks,return_exceptions=True)
        await ws.close()
    return ws

def app():
    a=web.Application(); a.router.add_get('/',index); a.router.add_get('/live',bridge)
    a.router.add_get('/{name:live\\.js|capture\\.js}',js); a.router.add_static('/assets/',ROOT/'assets'); return a
if __name__=='__main__':
    KEY = read_key()
    print(f'SAARTHI | {MODEL} | {LOCAL_URL}')
    async def launch(a):
        asyncio.get_running_loop().call_later(1, lambda: webbrowser.open(LOCAL_URL))
    a=app(); a.on_startup.append(launch); web.run_app(a,host='127.0.0.1',port=PORT,access_log=None)

"""Independent REST authentication and minimal/full Live setup probes."""
import asyncio, json, sys
from aiohttp import ClientSession, ClientTimeout, WSMsgType
import server

BASE='https://generativelanguage.googleapis.com/v1beta/models'
async def rest(client, suffix):
    async with client.get(BASE+suffix, headers={'x-goog-api-key':server.KEY}) as r:
        body=await r.json(content_type=None)
        print('REST',suffix or '(model list)', 'HTTP',r.status)
        if r.status!=200:
            e=body.get('error',{}); print(server.safe_reason(e.get('message','')))
            for detail in e.get('details',[]):
                if detail.get('reason'): print('Google reason:',server.safe_reason(detail['reason']))
        return r.status,body

async def live(client,label,payload):
    print('\n'+label)
    try:
        async with client.ws_connect(server.URL,params={'key':server.KEY},heartbeat=20) as ws:
            await ws.send_json(payload)
            while True:
                m=await ws.receive(timeout=25)
                if m.type in (WSMsgType.TEXT,WSMsgType.BINARY):
                    data=json.loads(m.data)
                    if 'setupComplete' in data:
                        print('PASS: setupComplete'); return True
                    if 'error' in data:
                        print('FAIL:',server.safe_reason(data['error'].get('message','API error'))); return False
                else:
                    print('FAIL: close code',ws.close_code,'reason:',server.safe_reason(m.extra) or '(none)'); return False
    except Exception as e:
        print('FAIL:',type(e).__name__,getattr(e,'status','')); return False

async def main():
    server.KEY=server.read_key()
    print('AUTH FIX V3 | Model:',server.MODEL,'\nNo audio or camera will be sent.')
    async with ClientSession(timeout=ClientTimeout(total=35)) as client:
        try:
            status,body=await rest(client,'?pageSize=100')
            if status in (400,401,403):
                print('STOP: direct Google authentication/authorization failed before Live setup.'); return 1
            if status==200:
                print('Visible Live models on first page:', ', '.join(m['name'] for m in body.get('models',[]) if 'live' in m['name'].lower() or 'native-audio' in m['name'].lower()) or '(none on this page)')
            model_status,_=await rest(client,'/'+server.MODEL)
            if model_status in (401,403):
                print('STOP: Google rejected model metadata authorization.'); return 1
        except Exception as e:
            print('REST request failed:',type(e).__name__)
        minimal={'setup':{'model':'models/'+server.MODEL,'generationConfig':{'responseModalities':['AUDIO']}}}
        if not await live(client,'1. Minimal Live setup',minimal): return 2
        if not await live(client,'2. Full SAARTHI setup',server.setup_payload()): return 3
        print('PASS: REST/Live probes completed; live audio playback not tested.'); return 0
if __name__=='__main__': sys.exit(asyncio.run(main()))

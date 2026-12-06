"""Upload a document through WhatsApp Web's real Document file chooser."""
import json
import sys
import time
from pathlib import Path

import requests
import websocket


def main(path: str, driver_port: str, recipient: str):
    expected = Path(path).name
    document_names = [expected]
    if Path(path).suffix.lower() in {".jpg", ".jpeg"}:
        # WhatsApp can append the detected JPEG extension to the uploaded name.
        document_names.append(f"{expected}.jpeg")
    session = requests.get(f"http://127.0.0.1:{driver_port}/sessions", timeout=5).json()["value"][0]
    debugger = session["capabilities"]["goog:chromeOptions"]["debuggerAddress"]
    debug = f"http://{debugger}"
    page = next(x for x in requests.get(f"{debug}/json", timeout=5).json()
                if x.get("type") == "page" and "web.whatsapp.com" in x.get("url", ""))
    ws = websocket.create_connection(page["webSocketDebuggerUrl"], timeout=15,
                                     suppress_origin=True)
    serial = 0

    def command(method, params=None):
        nonlocal serial
        serial += 1
        current = serial
        ws.send(json.dumps({"id": current, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(ws.recv())
            if msg.get("id") == current:
                if "error" in msg:
                    raise RuntimeError(msg["error"])
                return msg.get("result", {})

    command("Page.enable")
    command("DOM.enable")
    contact = command("Runtime.evaluate", {"returnByValue": True, "expression":
        "document.querySelector('[data-testid=conversation-info-header-chat-title]')?.innerText||''"})
    if contact.get("result", {}).get("value", "").strip().casefold() != recipient.strip().casefold():
        raise RuntimeError("The requested WhatsApp chat is not open")

    def sent_count():
        result = command("Runtime.evaluate", {"returnByValue": True, "expression": rf"""
          (() => {{
            const title = document.querySelector('[data-testid=conversation-info-header-chat-title]')?.innerText;
            if ((title || '').trim().toLowerCase() !== {json.dumps(recipient.strip().lower())}) return 0;
            return [...document.querySelectorAll('#main [data-testid=document-thumb]')]
              .filter(row => (row.innerText || '').split('\n').some(line => {json.dumps(document_names)}.includes(line.trim()))).length;
          }})()
        """})
        count = result.get("result", {}).get("value")
        if not isinstance(count, int):
            raise RuntimeError("WhatsApp document verification could not run")
        return count

    before = sent_count()
    command("Page.setInterceptFileChooserDialog", {"enabled": True})
    command("Runtime.evaluate", {"expression": "document.querySelector('[aria-label=Attach]').click()", "userGesture": True})
    time.sleep(.5)

    serial += 1
    click_id = serial
    ws.send(json.dumps({"id": click_id, "method": "Runtime.evaluate", "params": {
        "expression": "document.querySelector('[aria-label=Document]').click()", "userGesture": True}}))
    backend_node = None
    click_done = False
    deadline = time.time() + 10
    while time.time() < deadline and (not click_done or backend_node is None):
        msg = json.loads(ws.recv())
        if msg.get("id") == click_id:
            click_done = True
        if msg.get("method") == "Page.fileChooserOpened":
            backend_node = msg["params"]["backendNodeId"]
    if backend_node is None:
        raise RuntimeError("WhatsApp Document chooser was not intercepted")

    command("DOM.setFileInputFiles", {"files": [path], "backendNodeId": backend_node})
    preview = {}
    for _ in range(12):
        time.sleep(1)
        preview = command("Runtime.evaluate", {"returnByValue": True, "expression": f"""
          (() => {{
            const send = [...document.querySelectorAll('[aria-label^=Send]')]
              .find(x => {{ const r=x.getBoundingClientRect(); return r.width && r.height; }});
            return {{title: document.body.innerText.includes({json.dumps(expected)}),
                    send: Boolean(send), label: send?.getAttribute('aria-label')||''}};
          }})()
        """}).get("result", {}).get("value", {})
        if preview.get("title") and preview.get("send"):
            break
    if not preview.get("title") or not preview.get("send"):
        raise RuntimeError(f"Document preview verification failed: {preview}")

    command("Runtime.evaluate", {"expression": """
      (() => {
        const send = [...document.querySelectorAll('[aria-label^=Send]')]
          .find(x => { const r=x.getBoundingClientRect(); return r.width && r.height; });
        send.click(); return true;
      })()
    """})
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if sent_count() > before:
            print(json.dumps({"state": "sent", "filename": expected}, ensure_ascii=False))
            ws.close()
            return
        time.sleep(.5)
    ws.close()
    raise RuntimeError("WhatsApp send unconfirmed. Check the chat before retrying.")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3])

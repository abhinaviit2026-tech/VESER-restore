import { useLayoutEffect, useMemo, useRef, useState } from 'react';

const MCP_APP_VERSION = '2026-01-26';
const TOOL_NAME = /^[a-z][a-z0-9_]{0,79}$/;

function swiggyLink(value) {
  try {
    const url = new URL(value);
    const host = url.hostname;
    return url.protocol === 'https:' && !url.port && !url.username && !url.password
      && (host === 'swiggy.com' || host.endsWith('.swiggy.com')) ? url : null;
  } catch {
    return null;
  }
}

function widgetDocument(html, metadata) {
  const csp = metadata?.ui?.csp ?? metadata?.csp ?? metadata;
  const providerDomains = values => (Array.isArray(values) ? values : [])
    .filter(domain => typeof domain === 'string' && /^https:\/\/(?:\*\.)?(?:[a-z0-9-]+\.)*swiggy\.com$/.test(domain))
    .join(' ');
  const resources = providerDomains(csp?.resourceDomains);
  const connects = providerDomains(csp?.connectDomains);
  const policy = [
    "default-src 'none'", "base-uri 'none'", "object-src 'none'", "frame-src 'none'", "form-action 'none'",
    `script-src 'unsafe-inline' ${resources}`, `style-src 'unsafe-inline' ${resources}`,
    `img-src data: blob: ${resources}`, `font-src data: ${resources}`, `media-src blob: ${resources}`,
    connects ? `connect-src ${connects}` : "connect-src 'none'",
  ].join('; ');
  const meta = `<meta http-equiv="Content-Security-Policy" content="${policy}">`;
  if (/<head(?:\s[^>]*)?>/i.test(html)) {
    return html.replace(/<head(?:\s[^>]*)?>/i, head => head + meta);
  }
  return `<!doctype html><html><head>${meta}</head><body>${html}</body></html>`;
}

export default function SwiggyWidget({ widget, onToolCall }) {
  const frame = useRef(null);
  const callTool = useRef(onToolCall);
  const [height, setHeight] = useState(420);
  const [error, setError] = useState('');
  const html = widget?.html;
  const srcDoc = useMemo(() => html ? widgetDocument(html, widget.csp) : '', [html, widget?.csp]);
  const invocation = JSON.stringify([widget?.server, widget?.arguments, widget?.result]);
  const invocationRef = useRef(widget);

  useLayoutEffect(() => {
    callTool.current = onToolCall;
    invocationRef.current = widget;
  }, [onToolCall, widget]);

  useLayoutEffect(() => {
    if (!srcDoc) return undefined;
    setHeight(420);
    setError('');
    let active = true;
    let handshook = false;
    let initialized = false;
    let callsInFlight = 0;
    const originFrame = frame.current?.contentWindow;
    const deadline = setTimeout(() => {
      if (!initialized) setError('The official Swiggy view did not respond.');
    }, 9000);

    const post = packet => {
      if (active) originFrame?.postMessage({ jsonrpc: '2.0', ...packet }, '*');
    };
    const onMessage = async event => {
      if (event.source !== originFrame || event.origin !== 'null') return;
      const message = event.data;
      if (message?.jsonrpc !== '2.0' || typeof message.method !== 'string') return;
      const { id, method, params } = message;
      const expectsResponse = typeof id === 'string' || typeof id === 'number';
      const respond = result => { if (expectsResponse) post({ id, result }); };
      const reject = (code, message) => { if (expectsResponse) post({ id, error: { code, message } }); };

      if (method === 'ui/initialize') {
        if (!expectsResponse) return;
        handshook = true;
        respond({
          protocolVersion: MCP_APP_VERSION,
          hostInfo: { name: 'VESPER', version: '1.0' },
          hostCapabilities: { serverTools: {}, openLinks: {} },
          hostContext: {
            theme: 'light', displayMode: 'inline', availableDisplayModes: ['inline'],
            platform: 'desktop', locale: navigator.language,
          },
        });
        return;
      }
      if (method === 'ui/notifications/initialized' && handshook && !initialized) {
        initialized = true;
        clearTimeout(deadline);
        setError('');
        const current = invocationRef.current;
        post({ method: 'ui/notifications/tool-input', params: { arguments: current.arguments ?? {} } });
        if (current.result != null) post({ method: 'ui/notifications/tool-result', params: current.result });
        return;
      }
      if (!initialized) return;

      if (method === 'ui/notifications/size-changed' || method === 'ui/resize') {
        const next = params?.height;
        if (Number.isFinite(next) && next > 0) setHeight(Math.max(100, Math.min(1200, Math.round(next))));
        respond({});
        return;
      }
      if (method === 'ping') { respond({}); return; }
      if (method === 'ui/request-display-mode') { respond({ mode: 'inline' }); return; }
      if (method === 'ui/open-link') {
        const url = swiggyLink(params?.url);
        if (!url) { respond({ isError: true }); return; }
        const tab = window.open('about:blank', '_blank');
        if (!tab) { respond({ isError: true }); return; }
        tab.opener = null;
        tab.location.replace(url.href);
        respond({});
        return;
      }
      let { name, arguments: args = {} } = params ?? {};
      if (method === 'ui/message' && params?.role === 'user' && params.content?.length === 1) {
        const block = params.content[0];
        const restaurant = block?.type === 'text' && /^Search for dishes in (.{1,180})$/.exec(block.text);
        if (restaurant) {
          name = 'browse_restaurant_from_widget';
          args = { name: restaurant[1] };
        }
      }
      if ((!name || method !== 'tools/call' && name !== 'browse_restaurant_from_widget') || !expectsResponse) {
        reject(-32601, 'This request is unavailable in the Swiggy view.');
        return;
      }
      if (typeof name !== 'string' || !TOOL_NAME.test(name) || !args || typeof args !== 'object' || Array.isArray(args)) {
        reject(-32602, 'The Swiggy tool input is invalid.');
        return;
      }
      if (!callTool.current || callsInFlight) {
        reject(-32000, 'Wait for the current Swiggy action to finish.');
        return;
      }
      callsInFlight += 1;
      try {
        const result = await callTool.current(name, args);
        respond(method === 'ui/message' ? { isError: Boolean(result?.isError) } : result);
      } catch {
        respond({ isError: true, content: [{ type: 'text', text: 'Swiggy could not complete this action.' }] });
      } finally {
        callsInFlight -= 1;
      }
    };

    window.addEventListener('message', onMessage);
    return () => {
      active = false;
      clearTimeout(deadline);
      window.removeEventListener('message', onMessage);
    };
  }, [srcDoc, invocation]);

  if (!srcDoc) return null;
  return <div className="swiggy-official">
    <iframe
      key={invocation}
      ref={frame}
      title="Official Swiggy view"
      sandbox="allow-scripts"
      referrerPolicy="no-referrer"
      srcDoc={srcDoc}
      style={{ display: 'block', width: '100%', height, border: 0, borderRadius: 8 }}
    />
    {error && <p role="status">{error}</p>}
  </div>;
}

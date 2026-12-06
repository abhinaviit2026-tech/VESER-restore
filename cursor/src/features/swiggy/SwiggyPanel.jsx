import { useEffect, useRef, useState } from 'react';
import { useVesper } from '../../VesperContext.jsx';
import SwiggyWidget from './SwiggyWidget.jsx';
import './swiggy.css';

const services = { food: 'Food', instamart: 'Instamart', dineout: 'Dineout', scenes: 'Scenes' };
const names = {
  'shopping.search.started': 'Searching Swiggy…', 'shopping.search.completed': 'Search results',
  'shopping.restaurant.selected': 'Opening restaurant…', 'shopping.menu.loaded': 'Menu',
  'shopping.cart.updated': 'Cart updated', 'shopping.cart.loaded': 'Current cart',
  'shopping.checkout.ready': 'Checkout', 'shopping.confirmation.required': 'Review and confirm',
  'shopping.order.submitted': 'Submitting to Swiggy…', 'shopping.order.confirmed': 'Confirmed by Swiggy',
  'shopping.tracking.updated': 'Tracking', 'shopping.operation.started': 'Waiting for Swiggy…',
};
const labels = value => value.replaceAll('_', ' ').replace(/([a-z])([A-Z])/g, '$1 $2');
function allowedLink(value) {
  try {
    const url = new URL(value);
    if (url.username || url.password) return false;
    return (url.protocol === 'upi:' && url.host === 'pay') ||
      (url.protocol === 'https:' && (url.hostname === 'swiggy.com' || url.hostname.endsWith('.swiggy.com')));
  } catch {
    return false;
  }
}

export function SwiggySettings() {
  const { connected, request } = useVesper();
  const [status, setStatus] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!connected) return undefined;
    let alive = true;
    const refresh = () => request('swiggy', { action: 'status' })
      .then(reply => { if (alive) setStatus(reply.status); })
      .catch(() => {});
    refresh();
    const timer = setInterval(refresh, 3500);
    return () => { alive = false; clearInterval(timer); };
  }, [connected, request]);

  async function connect() {
    const auth = window.open('about:blank', '_blank');
    if (!auth) { setError('Allow VESPER to open the Swiggy sign-in tab.'); return; }
    auth.opener = null;
    setBusy(true);
    setError('');
    try {
      const { url } = await request('swiggy', { action: 'connect' });
      if (!/^https:\/\/mcp(?:-staging)?\.swiggy\.com\/auth\/authorize\?/.test(url)) {
        throw new Error('Swiggy did not return an official authorization link.');
      }
      auth.location.href = url;
      setStatus(previous => ({ ...previous, connecting: true, error: '' }));
    } catch (failure) {
      auth.close();
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }

  return <section className="cc-panel cc-swiggy">
    <h3>Swiggy</h3>
    <p>{!connected ? 'Connect VESPER to activate Swiggy.' : status?.connected ? 'Swiggy account connected.'
      : status?.connecting ? 'Complete phone and OTP verification in the Swiggy tab.'
        : 'Food, Instamart, Dineout and Scenes in VESPER.'}</p>
    <button type="button" disabled={!connected || busy} onClick={status?.connected
      ? () => request('swiggy', { action: 'open' }).catch(failure => setError(failure.message))
      : connect}>{busy ? 'Connecting…' : status?.connected ? 'Open Swiggy' : 'Connect Swiggy'}</button>
    {(error || status?.error) && <p role="alert" className="cc-error">{error || status.error}</p>}
  </section>;
}

function SwiggyResult({ value, onSelect, selectedId, field = '' }) {
  if (value == null || value === '') return null;
  if (Array.isArray(value)) return <div className="swiggy-records">{value.map((entry, index) =>
    <SwiggyResult key={index} value={entry} field={field} onSelect={onSelect} selectedId={selectedId} />)}</div>;
  if (typeof value !== 'object') {
    if (typeof value === 'string' && /image|thumbnail|logo|photo|qr/i.test(field) && /^https:\/\//i.test(value)) {
      return <img src={value} alt={labels(field)} loading="lazy" referrerPolicy="no-referrer" />;
    }
    if (typeof value === 'string' && /payment|upi|intent/i.test(field) && allowedLink(value)) {
      return <a href={value} target="_blank" rel="noreferrer">Open payment authorization</a>;
    }
    return <span>{String(value)}</span>;
  }
  const title = [value.name, value.title, value.restaurantName, value.productName, value.itemName]
    .find(candidate => typeof candidate === 'string' && candidate.trim());
  const selectable = (value.restaurantId || value.eventId || value.itemId || value.menu_item_id
    || value.spinId || value.productId || value.id) && title;
  const highlighted = selectedId != null && title && String(value.restaurantId || value.id) === String(selectedId);
  return <div className={highlighted ? 'swiggy-record swiggy-highlighted' : 'swiggy-record'}>
    {title && <strong>{title}</strong>}
    {selectable && onSelect && <button className="swiggy-select" onClick={() => onSelect(value)}>Select</button>}
    {Object.entries(value).filter(([key, entry]) => entry !== title &&
      !/access.?token|refresh.?token|client.?secret|html/i.test(key)).map(([key, entry]) =>
      <div className="swiggy-field" key={key}><small>{labels(key)}</small>
        <SwiggyResult value={entry} field={key} onSelect={onSelect} selectedId={selectedId} />
      </div>)}
  </div>;
}

export default function SwiggyPanel({ session, close }) {
  const { request } = useVesper();
  const [server, setServer] = useState(session.server || 'food');
  const [tools, setTools] = useState([]);
  const [selected, setSelected] = useState('');
  const [fields, setFields] = useState({});
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [mode, setMode] = useState('');
  const [widget, setWidget] = useState(null);
  const [widgetError, setWidgetError] = useState('');
  const [position, setPosition] = useState(null);
  const drag = useRef(null);
  const windowRef = useRef(null);
  const lastFields = useRef({});

  useEffect(() => {
    if (session.server) setServer(session.server);
  }, [session.server]);

  useEffect(() => {
    let alive = true;
    setTools([]);
    setSelected('');
    setError('');
    request('swiggy', { action: 'catalog', server }).then(({ tools: catalog }) => {
      if (!alive) return;
      setTools(catalog);
      setSelected((catalog.find(tool => tool.name.startsWith('search')) || catalog[0])?.name || '');
    }).catch(failure => { if (alive) setError(failure.message); });
    return () => { alive = false; };
  }, [request, server]);

  const schema = tools.find(tool => tool.name === selected)?.inputSchema;
  const confirmation = session.confirmation;

  useEffect(() => {
    let active = true;
    setWidget(null);
    setWidgetError('');
    if (session.widget_id && !confirmation) {
      request('swiggy', { action: 'widget', widget_id: session.widget_id })
        .then(reply => { if (active) setWidget(reply.widget); })
        .catch(failure => { if (active) setWidgetError(failure.message); });
    }
    return () => { active = false; };
  }, [request, session.widget_id, confirmation]);

  async function act(action, extras) {
    setBusy(true);
    setError('');
    try {
      await request('swiggy', { action, server, ...extras });
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }

  function submit(event) {
    event.preventDefault();
    try {
      const args = {};
      Object.entries(schema?.properties || {}).forEach(([key, field]) => {
        const value = fields[key];
        if (value == null || value === '') return;
        args[key] = ['object', 'array', 'boolean', 'number', 'integer'].includes(field.type) ? JSON.parse(value) : value;
      });
      lastFields.current = { ...lastFields.current, ...args };
      act('call', { tool: selected, arguments: args });
    } catch {
      setError('Check the number or JSON value in the form.');
    }
  }

  function selectResult(item) {
    const options = {
      food: 'get_restaurant_menu',
      dineout: 'get_restaurant_details',
      scenes: 'get_event_details',
    };
    const next = options[server];
    const nextSchema = tools.find(tool => tool.name === next)?.inputSchema;
    const selectedIds = { ...lastFields.current, ...item,
      restaurantId: item.restaurantId ?? item.id ?? lastFields.current.restaurantId,
      eventId: item.eventId ?? item.id ?? lastFields.current.eventId };
    const menuId = item.menu_item_id || item.itemId ||
      (session.tool === 'get_restaurant_menu' && item.price != null ? item.id : null);
    if (item.spinId || item.productId || menuId) {
      if (server === 'instamart' && item.spinId) {
        setSelected('update_cart');
        setFields({ items: JSON.stringify([{ spinId: item.spinId, quantity: 1 }]),
          selectedAddressId: lastFields.current.addressId || '' });
      } else if (server === 'food') {
        setSelected('update_food_cart');
        setFields({ restaurantId: item.restaurant_id || lastFields.current.restaurantId || '',
          addressId: lastFields.current.addressId || '',
          cartItems: JSON.stringify([{ menu_item_id: menuId, quantity: 1 }]) });
      }
      return;
    }
    if (!nextSchema) return;
    setSelected(next);
    const args = Object.fromEntries(Object.keys(nextSchema.properties || {}).filter(key =>
      selectedIds[key] != null).map(key => [key, selectedIds[key]]));
    setFields(Object.fromEntries(Object.entries(args).map(([key, value]) => [
      key, typeof value === 'string' ? value : JSON.stringify(value),
    ])));
    lastFields.current = { ...lastFields.current, ...args };
    if ((nextSchema.required || []).every(key => key in args)) act('call', { tool: next, arguments: args });
  }

  const title = names[session.event] || (session.tool ? labels(session.tool) : 'Shopping');
  return <aside className={`swiggy-window ${mode}`} ref={windowRef} aria-label="Swiggy shopping"
    style={position && !mode ? { left: position.left, top: position.top, right: 'auto' } : undefined}>
    <header className="swiggy-window-bar" onPointerDown={event => {
      if (event.target.closest('button') || mode) return;
      const bounds = windowRef.current.getBoundingClientRect();
      drag.current = [event.clientX - bounds.left, event.clientY - bounds.top];
      event.currentTarget.setPointerCapture(event.pointerId);
    }} onPointerMove={event => {
      if (drag.current) setPosition({
        left: Math.max(0, Math.min(innerWidth - 120, event.clientX - drag.current[0])),
        top: Math.max(0, Math.min(innerHeight - 70, event.clientY - drag.current[1])),
      });
    }} onPointerUp={() => { drag.current = null; }} onPointerCancel={() => { drag.current = null; }}>
      <b>Swiggy</b><span className="swiggy-origin">Official MCP</span>
      <button type="button" className="swiggy-site" onClick={() => act('official_site')}>Website ↗</button>
      <button aria-label="Minimize Swiggy" onClick={() => setMode(mode === 'minimized' ? '' : 'minimized')}>−</button>
      <button aria-label="Maximize Swiggy" onClick={() => setMode(mode === 'maximized' ? '' : 'maximized')}>□</button>
      <button aria-label="Close Swiggy" onClick={close}>×</button>
    </header>
    {mode !== 'minimized' && <div className="swiggy-body">
      <nav aria-label="Service">{Object.entries(services).map(([key, label]) =>
        <button key={key} type="button" aria-pressed={server === key}
          onClick={() => { setServer(key); setFields({}); }}>{label}</button>
      )}</nav>
      <form onSubmit={submit} className="swiggy-form">
        {!!tools.length && <label>Action<select value={selected} onChange={event => {
          setSelected(event.target.value); setFields({});
        }}>{tools.map(tool => <option key={tool.name} value={tool.name}>{labels(tool.name)}</option>)}</select></label>}
        {Object.entries(schema?.properties || {}).map(([key, field]) => <label key={key}>
          {labels(key)}{schema.required?.includes(key) ? ' *' : ''}
          <input value={fields[key] || ''} title={field.description} required={schema.required?.includes(key)}
            placeholder={field.enum?.join(' / ') || (['object', 'array'].includes(field.type) ? 'JSON' : '')}
            onChange={event => setFields(previous => ({ ...previous, [key]: event.target.value }))} />
        </label>)}
        {selected && <button type="submit" disabled={busy}>Run action</button>}
      </form>
      <div className="swiggy-activity" aria-live="polite"><b>{title}</b>
        {session.event === 'shopping.restaurant.selected' && <span key={session.revision}
          className="swiggy-cursor" aria-hidden="true">➤</span>}
        {session.query && <span key={session.query} className="swiggy-query">{session.query}</span>}
        {(busy || session.event?.endsWith('.started') && session.tool) && <progress aria-label="Swiggy request running" />}
      </div>
      {(error || session.error) && <p role="alert">{error || session.error}</p>}
      {widgetError && <p role="status">{widgetError} Showing the live MCP result below.</p>}
      {confirmation && <section className="swiggy-confirm">
        <strong>Confirm {labels(confirmation.tool)}</strong>
        <SwiggyResult value={confirmation.arguments} />
        <SwiggyResult value={confirmation.cart} />
        <button disabled={busy} onClick={() => act('confirm', { approval_id: confirmation.id, accepted: true })}>Confirm with Swiggy</button>
        <button disabled={busy} onClick={() => act('confirm', { approval_id: confirmation.id, accepted: false })}>Cancel</button>
      </section>}
      {!confirmation && (widget
        ? <SwiggyWidget key={widget.id} widget={widget} onToolCall={(tool, args) =>
          request('swiggy', { action: 'widget_call', widget_id: widget.id, tool, arguments: args })
            .then(reply => reply.result)} />
        : <SwiggyResult value={session.result} onSelect={selectResult} selectedId={session.selectedId} />)}
    </div>}
  </aside>;
}

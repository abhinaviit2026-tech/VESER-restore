import { useEffect, useMemo, useState } from 'react';
import { useVesper } from '../VesperContext.jsx';
import { subscribeEvents } from '../vesperSocket.js';
import './IntegrationHub.css';

const pretty = (value = '') => value === 'ext:gmail' ? 'Gmail MCP' : value
  .split('.').pop()
  .replaceAll('_', ' ')
  .replace(/\b\w/g, (letter) => letter.toUpperCase());

const serviceIcon = (name) => ({
  meta: '◎', google: 'G', slack: '#', discord: '◈', notion: 'N',
  github: '⌘', gitlab: '◆', trello: '▦', linear: 'L', maps: '⌖',
  youtube: '▶', web: '◉', filesystem: '▤', terminal: '>_', docker: '⬡',
  browser_automation: '↗', llm: '✦',
}[name] || '◇');

function parseValue(param, value) {
  if (param.type === 'integer') return Number.parseInt(value, 10);
  if (param.type === 'number') return Number(value);
  if (param.type === 'boolean') return Boolean(value);
  if (param.type === 'array' || param.type === 'object') {
    if (!value) return param.type === 'array' ? [] : {};
    return JSON.parse(value);
  }
  return value;
}

function localDateTime(timestamp) {
  if (!timestamp) return '';
  return new Date(timestamp * 1000).toLocaleString([], {
    dateStyle: 'medium', timeStyle: 'short',
  });
}

function minLocalDateTime() {
  const date = new Date(Date.now() + 60_000);
  date.setMinutes(date.getMinutes() - date.getTimezoneOffset());
  return date.toISOString().slice(0, 16);
}

export default function IntegrationHub({ onBack }) {
  const { connected, request } = useVesper();
  const [connectors, setConnectors] = useState([]);
  const [tools, setTools] = useState([]);
  const [schedules, setSchedules] = useState([]);
  const [selectedConnector, setSelectedConnector] = useState('meta');
  const [selectedTool, setSelectedTool] = useState('');
  const [values, setValues] = useState({});
  const [scheduleOn, setScheduleOn] = useState(false);
  const [runAt, setRunAt] = useState('');
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(false);
  const [notice, setNotice] = useState(null);
  const [secretValues, setSecretValues] = useState({});

  const load = async () => {
    if (!connected) return;
    setLoading(true);
    setNotice(null);
    try {
      const [connectorReply, toolReply, scheduleReply] = await Promise.all([
        request('mcp_list'), request('tools_list'), request('schedule_list'),
      ]);
      const nextConnectors = connectorReply.connectors || [];
      setConnectors(nextConnectors);
      setTools(toolReply.tools || []);
      setSchedules(scheduleReply.schedules || []);
      setSelectedConnector((current) =>
        nextConnectors.some((item) => item.name === current)
          ? current
          : (nextConnectors[0]?.name || '')
      );
    } catch (error) {
      setNotice({ ok: false, text: error.message === 'offline'
        ? 'VESPER bridge is offline. Start vesper_bridge.py first.'
        : error.message });
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { load(); }, [connected]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => subscribeEvents((event) => {
    if (event.type !== 'schedule_update' || !event.schedule) return;
    setSchedules((current) => {
      const exists = current.some((item) => item.id === event.schedule.id);
      return exists
        ? current.map((item) => item.id === event.schedule.id ? event.schedule : item)
        : [...current, event.schedule];
    });
  }), []);

  const connector = connectors.find((item) => item.name === selectedConnector);
  const connectorTools = useMemo(
    () => tools.filter((tool) => tool.connector === selectedConnector),
    [tools, selectedConnector]
  );
  const tool = connectorTools.find((item) => item.name === selectedTool) || connectorTools[0];

  useEffect(() => {
    setSelectedTool(connectorTools[0]?.name || '');
    setValues({});
    setSecretValues({});
    setNotice(null);
  }, [selectedConnector, tools]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (tool && tool.name !== selectedTool) setSelectedTool(tool.name);
  }, [tool, selectedTool]);

  const refreshConnector = async () => {
    const reply = await request('mcp_list');
    setConnectors(reply.connectors || []);
  };

  const refreshTools = async () => {
    const reply = await request('tools_list');
    setTools(reply.tools || []);
  };

  const toggleConnector = async () => {
    if (!connector) return;
    setBusy(true);
    setNotice(null);
    try {
      await request('mcp_toggle', { name: connector.name, enable: !connector.loaded });
      await Promise.all([refreshConnector(), refreshTools()]);
      setNotice({ ok: true, text: `${pretty(connector.name)} ${connector.loaded ? 'disabled' : 'enabled'}.` });
    } catch (error) {
      setNotice({ ok: false, text: error.message });
    } finally {
      setBusy(false);
    }
  };

  const connectGmail = async () => {
    setBusy(true);
    try {
      const reply = await request('gmail_auth_start');
      if (!reply.ok) throw new Error(reply.error || 'Google sign-in could not start.');
      setNotice({ ok: true, text: reply.message });
    } catch (error) {
      setNotice({ ok: false, text: error.message });
    } finally {
      setBusy(false);
    }
  };

  const saveSecrets = async () => {
    const entries = Object.entries(secretValues).filter(([, value]) => value.trim());
    if (!entries.length) {
      setNotice({ ok: false, text: 'Enter at least one credential.' });
      return;
    }
    setBusy(true);
    try {
      for (const [key, value] of entries) {
        await request('secret_set', { connector: connector.name, key, value });
      }
      await refreshConnector();
      setSecretValues({});
      setNotice({ ok: true, text: `${pretty(connector.name)} credentials saved.` });
    } catch (error) {
      setNotice({ ok: false, text: error.message });
    } finally {
      setBusy(false);
    }
  };

  const buildArgs = () => {
    const args = {};
    for (const param of tool?.params || []) {
      const raw = values[param.name];
      if ((raw === '' || raw == null) && !param.required) continue;
      if ((raw === '' || raw == null) && param.required) throw new Error(`${pretty(param.name)} is required.`);
      args[param.name] = parseValue(param, raw);
    }
    return args;
  };

  const execute = async (event) => {
    event.preventDefault();
    if (!tool) return;
    setBusy(true);
    setNotice(null);
    try {
      const args = buildArgs();
      if (scheduleOn) {
        const timestamp = new Date(runAt).getTime() / 1000;
        if (!runAt || !Number.isFinite(timestamp)) throw new Error('Choose a valid date and time.');
        const reply = await request('schedule_create', { tool: tool.name, args, run_at: timestamp });
        setSchedules((current) => [...current, reply.schedule]);
        setNotice({ ok: true, text: `Scheduled for ${new Date(timestamp * 1000).toLocaleString()}.` });
      } else {
        const reply = await request('tool_run', { tool: tool.name, args });
        setNotice({ ok: true, text: reply.summary || String(reply.value ?? 'Done.') });
      }
    } catch (error) {
      setNotice({ ok: false, text: error.message });
    } finally {
      setBusy(false);
    }
  };

  const cancelSchedule = async (id) => {
    try {
      const reply = await request('schedule_cancel', { schedule_id: id });
      setSchedules((current) => current.map((item) => item.id === id ? reply.schedule : item));
    } catch (error) {
      setNotice({ ok: false, text: error.message });
    }
  };

  return (
    <div className="integration-page">
      <div className="integration-glow" />
      <header className="integration-header">
        <button className="integration-back" onClick={onBack}>← Work</button>
        <div>
          <p className="integration-kicker">VESPER OS</p>
          <h2>Connectivity</h2>
        </div>
        <span className={`bridge-pill ${connected ? 'is-online' : ''}`}>
          <i />{connected ? 'Bridge online' : 'Bridge offline'}
        </span>
      </header>

      <main className="integration-shell">
        <aside className="service-list">
          <div className="service-list-title">MCP services <span>{connectors.length}</span></div>
          {loading && <div className="integration-empty">Loading services…</div>}
          {connectors.map((item) => (
            <button
              key={item.name}
              className={`service-item ${item.name === selectedConnector ? 'is-active' : ''}`}
              onClick={() => setSelectedConnector(item.name)}
            >
              <b>{serviceIcon(item.name)}</b>
              <span><strong>{pretty(item.name)}</strong><small>{item.description}</small></span>
              <i className={item.loaded && item.healthy ? 'is-ready' : ''} />
            </button>
          ))}
        </aside>

        <section className="integration-content">
          {!connector ? (
            <div className="integration-empty">{connected ? 'No connectors found.' : 'Start the VESPER bridge to load MCPs.'}</div>
          ) : (
            <>
              <div className="connector-summary">
                <div className="connector-mark">{serviceIcon(connector.name)}</div>
                <div><h3>{pretty(connector.name)}</h3><p>{connector.message || connector.description}</p></div>
                {connector.name === 'ext:gmail' ? (
                  <button className="connector-toggle" onClick={load} disabled={busy}>Refresh</button>
                ) : (
                  <button className={`connector-toggle ${connector.loaded ? 'is-on' : ''}`} onClick={toggleConnector} disabled={busy}>
                    {connector.loaded ? 'Enabled' : 'Enable'}
                  </button>
                )}
              </div>

              {connector.name === 'ext:gmail' && !connector.healthy && (
                <div className="credential-box">
                  <div><h4>Connect Gmail</h4><p>Authorize the local OAuth client in your browser.</p></div>
                  <button onClick={connectGmail} disabled={busy}>Connect Google account</button>
                </div>
              )}

              {connector.env_vars?.length > 0 && !connector.healthy && (
                <div className="credential-box">
                  <div><h4>Connect account</h4><p>Credentials are stored locally in your VESPER environment.</p></div>
                  <div className="credential-fields">
                    {connector.env_vars.map((key) => (
                      <input key={key} type="password" placeholder={pretty(key)} value={secretValues[key] || ''}
                        onChange={(event) => setSecretValues((current) => ({ ...current, [key]: event.target.value }))} />
                    ))}
                    <button onClick={saveSecrets} disabled={busy}>Save & connect</button>
                  </div>
                </div>
              )}

              <form className="tool-card" onSubmit={execute}>
                <div className="tool-card-heading">
                  <div><span>Action</span><h4>What should {pretty(connector.name)} do?</h4></div>
                  <select value={tool?.name || ''} onChange={(event) => { setSelectedTool(event.target.value); setValues({}); }}>
                    {connectorTools.map((item) => <option key={item.name} value={item.name}>{pretty(item.name)}</option>)}
                  </select>
                </div>

                {tool ? (
                  <>
                    <p className="tool-description">{tool.description}</p>
                    <div className="dynamic-fields">
                      {tool.params.map((param) => (
                        <label key={param.name} className={param.type === 'boolean' ? 'checkbox-field' : ''}>
                          <span>{pretty(param.name)}{param.required && <em>*</em>}</span>
                          {param.enum ? (
                            <select value={values[param.name] ?? ''} onChange={(event) => setValues((current) => ({ ...current, [param.name]: event.target.value }))}>
                              <option value="">Select…</option>
                              {param.enum.map((option) => <option key={String(option)} value={option}>{String(option)}</option>)}
                            </select>
                          ) : param.type === 'boolean' ? (
                            <input type="checkbox" checked={Boolean(values[param.name])} onChange={(event) => setValues((current) => ({ ...current, [param.name]: event.target.checked }))} />
                          ) : param.type === 'array' || param.type === 'object' || /body|message|caption|content/i.test(param.name) ? (
                            <textarea rows="3" placeholder={param.description || pretty(param.name)} value={values[param.name] ?? ''} onChange={(event) => setValues((current) => ({ ...current, [param.name]: event.target.value }))} />
                          ) : (
                            <input type={param.type === 'number' || param.type === 'integer' ? 'number' : 'text'} placeholder={param.description || pretty(param.name)} value={values[param.name] ?? ''} onChange={(event) => setValues((current) => ({ ...current, [param.name]: event.target.value }))} />
                          )}
                        </label>
                      ))}
                    </div>

                    <div className="schedule-row">
                      <label className="schedule-switch"><input type="checkbox" checked={scheduleOn} onChange={(event) => setScheduleOn(event.target.checked)} /><i /><span>Schedule this action</span></label>
                      {scheduleOn && <input className="schedule-time" type="datetime-local" value={runAt} min={minLocalDateTime()} onChange={(event) => setRunAt(event.target.value)} />}
                    </div>
                    <button className="run-tool" disabled={busy || !connector.loaded}>{busy ? 'Working…' : scheduleOn ? 'Schedule action' : 'Run now'}<span>→</span></button>
                  </>
                ) : <div className="integration-empty">This connector has no available tools.</div>}
              </form>

              {notice && <div className={`integration-notice ${notice.ok ? 'is-success' : 'is-error'}`}>{notice.text}</div>}

              <div className="schedule-list">
                <div className="schedule-list-head"><h4>Scheduled actions</h4><button onClick={load}>Refresh</button></div>
                {schedules.length === 0 ? <p>No scheduled actions yet.</p> : schedules.slice().reverse().map((item) => (
                  <div className="schedule-item" key={item.id}>
                    <span className={`schedule-status is-${item.status}`} />
                    <div><strong>{pretty(item.tool)}</strong><small>{localDateTime(item.run_at)} · {item.status}</small></div>
                    {item.status === 'pending' && <button onClick={() => cancelSchedule(item.id)}>Cancel</button>}
                  </div>
                ))}
              </div>
            </>
          )}
        </section>
      </main>
    </div>
  );
}

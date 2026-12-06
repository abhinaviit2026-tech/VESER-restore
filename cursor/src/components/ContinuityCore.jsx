import { useCallback, useEffect, useState } from 'react';
import { subscribeEvents } from '../vesperSocket.js';
import { useVesper } from '../VesperContext.jsx';
import VoiceSettings from './VoiceSettings.jsx';
import { SwiggySettings } from '../features/swiggy/SwiggyPanel.jsx';
import './ContinuityCore.css';
import './SelfModel.css';

const age = value => {
  if (!value) return '—';
  const seconds = Math.max(0, Date.now() / 1000 - value);
  if (seconds < 60) return 'now';
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h ago`;
  return `${Math.floor(seconds / 86400)}d ago`;
};

export default function ContinuityCore({ voiceSettings }) {
  const { request, connected } = useVesper();
  const [state, setState] = useState(null);
  const [capabilities, setCapabilities] = useState(null);
  const [query, setQuery] = useState('');
  const [results, setResults] = useState(null);
  const [pin, setPin] = useState('');
  const [directory, setDirectory] = useState('');
  const [organize, setOrganize] = useState(null);
  const [filePath, setFilePath] = useState('vesper.py');
  const [fileInfo, setFileInfo] = useState(null);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');

  const refresh = useCallback(async (force = false) => {
    if (!connected) return;
    try {
      if (force) await request('system_awareness', { force: true });
      const [response, self] = await Promise.all([
        request('continuity_state', { include_telemetry: true }), request('capability_state')
      ]);
      setState(response.state); setCapabilities(self.state); setError('');
    } catch (e) { setError(e.message); }
  }, [connected, request]);

  useEffect(() => { refresh(); const timer = setInterval(refresh, 20000); return () => clearInterval(timer); }, [refresh]);
  useEffect(() => subscribeEvents(event => {
    if (event.type === 'continuity_reflection') refresh();
    if (event.type === 'capability_update' && event.state) setCapabilities(event.state);
  }), [refresh]);

  const act = async (name, fn) => {
    setBusy(name);
    try { await fn(); setError(''); await refresh(); }
    catch (e) { setError(e.message); }
    finally { setBusy(''); }
  };

  const search = async event => {
    event.preventDefault();
    if (!query.trim()) { setResults(null); return; }
    await act('search', async () => setResults((await request('continuity_search', { query })).items || []));
  };

  const configure = key => act('config', () => request('continuity_config', {
    ...state.settings, [key]: !state.settings[key]
  }));

  const previewOrganize = () => act('organize', async () => {
    if (!directory.trim()) throw new Error('Choose a directory first.');
    const result = await request('workspace_preview', { kind: 'organize', payload: { directory } });
    setOrganize(result.transaction);
  });

  const commitOrganize = () => act('organize', async () => {
    await request('workspace_commit', { transaction_id: organize.id }); setOrganize(null); setDirectory('');
  });

  const inspectFile = () => act('inspect', async () => {
    const result = await request('capability_inspect_file', { path: filePath }); setFileInfo(result.file);
  });

  const telemetry = state?.telemetry || {};
  const perf = telemetry.performance || {};
  const network = telemetry.network || {};
  const events = results ?? state?.recent ?? [];
  const latestThoughts = state?.reflections?.slice(-1)[0]?.ideas || [];

  return <main className="continuity-core">
    <SwiggySettings />
    <header><div><small>CONTINUITY KERNEL</small><h2>Vesper remembers.</h2><p>Observation → memory → reflection → suggestion. Actions still require your approval.</p></div><button onClick={() => refresh(true)}>Refresh awareness</button></header>
    {error && <p className="cc-error">{error}</p>}
    {!connected && <p className="cc-error">Start vesper_bridge.py to load persistent context.</p>}

    <VoiceSettings {...voiceSettings} />

    <section className="cc-recap">
      <span>LAST SESSION</span><h3>{state?.recap?.message || 'Loading continuity…'}</h3>
      <p>{state?.recap?.unfinished?.length || 0} unresolved threads · {state?.sessions?.length || 0} remembered sessions · {state?.profile?.turns || 0} learned turns</p>
      <div>{state?.recap?.last_session?.slice(-4).map(item => <article key={item.id}><b>{item.role}</b><p>{item.text}</p><time>{age(item.at)}</time></article>)}</div>
    </section>

    <section className="cc-metrics">
      <article><span>CPU</span><strong>{perf.cpu_percent ?? '—'}%</strong><em>{perf.cpu_count || '—'} logical cores</em></article>
      <article><span>MEMORY</span><strong>{perf.memory_percent ?? '—'}%</strong><em>{perf.memory_used_gb || '—'} / {perf.memory_total_gb || '—'} GB</em></article>
      <article><span>STORAGE</span><strong>{perf.disk_percent ?? '—'}%</strong><em>{perf.disk_free_gb || '—'} GB free</em></article>
      <article><span>WI-FI</span><strong>{network.wifi_connected ? network.ssid || 'Connected' : network.wifi_on ? 'Not connected' : 'Off'}</strong><em>{network.signal || network.radio || 'No signal data'}</em></article>
      <article><span>DEVICES</span><strong>{telemetry.devices?.count ?? '—'}</strong><em>present and healthy</em></article>
      <article><span>TEMPERATURE</span><strong>{telemetry.temperatures?.length ? `${Math.max(...telemetry.temperatures.map(x => x.celsius))}°C` : 'Unavailable'}</strong><em>{telemetry.temperature_note}</em></article>
    </section>

    <section className="cc-panel cc-self-model"><header><div><span>CAPABILITY SELF-MODEL</span><h3>I know what exists inside me.</h3></div><button onClick={() => act('rescan', async () => setCapabilities((await request('capability_rescan')).state))}>{busy === 'rescan' ? 'Scanning…' : 'Scan my code'}</button></header>
      {capabilities?.announcement && <div className="cc-update"><b>NEW SELF-UPDATE DETECTED</b><p>{capabilities.announcement}</p><button onClick={() => act('ack', () => request('capability_acknowledge'))}>Acknowledge</button></div>}
      <div className="cc-cap-counts">{Object.entries(capabilities?.counts || {}).map(([key, value]) => <article key={key}><strong>{value}</strong><span>{key}</span></article>)}</div>
      <div className="cc-cap-tools">{(capabilities?.tools || []).map(tool => <article key={`${tool.name}-${tool.source}`}><b>{tool.name}</b><small>{tool.description || tool.source}</small></article>)}</div>
      <div className="cc-file-inspector"><div><span>GROUNDED FILE SENSE</span><p>Vesper checks whether its own file really exists and what is actually inside it.</p></div><div className="cc-input"><input value={filePath} onChange={e => setFilePath(e.target.value)} placeholder="vesper.py"/><button onClick={inspectFile}>Inspect</button></div>{fileInfo && <pre>{fileInfo.exists ? `${fileInfo.path} · ${fileInfo.size} bytes\nPurpose: ${fileInfo.summary || 'No description'}\nClasses: ${(fileInfo.classes || []).join(', ')}\nFunctions: ${(fileInfo.functions || []).join(', ')}\n\n${fileInfo.snippet || ''}` : `${fileInfo.path} does not exist.`}</pre>}</div>
    </section>

    <div className="cc-columns">
      <section className="cc-panel cc-thoughts"><header><div><span>REFLECTION / IMAGINATION</span><h3>What Vesper noticed</h3></div><button onClick={() => act('reflect', () => request('continuity_reflect'))}>{busy === 'reflect' ? 'Thinking…' : 'Reflect now'}</button></header>
        {!latestThoughts.length && <p>No reflection yet.</p>}
        {latestThoughts.map((idea, index) => <article key={index}><i>{Math.round(idea.confidence * 100)}%</i><div><p>{idea.thought}</p><small>Basis: {idea.basis}</small></div></article>)}
      </section>
      <section className="cc-panel"><span>YOUR WORKING MODEL</span><h3>{state?.profile?.preferences?.language || 'Learning your style'}</h3><p>{state?.profile?.preferences?.response_style || 'adaptive'} responses · initiative: suggest first</p><div className="cc-topics">{Object.keys(state?.profile?.topics || {}).slice(0, 8).map(topic => <b key={topic}>{topic}</b>)}</div>
        <label><input type="checkbox" checked={state?.settings?.remember_context ?? true} onChange={() => configure('remember_context')}/> Remember complete context</label>
        <label><input type="checkbox" checked={state?.settings?.proactive_reflection ?? true} onChange={() => configure('proactive_reflection')}/> Proactive reflection</label>
      </section>
    </div>

    <div className="cc-columns">
      <section className="cc-panel"><span>MEMORY EXPLORER</span><form onSubmit={search}><input value={query} onChange={e => setQuery(e.target.value)} placeholder="What did we do last time?"/><button>{busy === 'search' ? 'Searching…' : 'Search'}</button></form><div className="cc-events">{events.slice(0, 16).map(item => <article key={item.id}><b>{item.role}</b><p>{item.text}</p><time>{age(item.at)}</time><button title="Forget this memory" onClick={() => act('forget', () => request('continuity_forget', { event_id: item.id }))}>×</button></article>)}</div></section>
      <section className="cc-panel"><span>PIN WHAT MATTERS</span><div className="cc-input"><input value={pin} onChange={e => setPin(e.target.value)} placeholder="A preference, goal, person, or project fact"/><button onClick={() => act('pin', async () => { await request('continuity_pin', { text: pin }); setPin(''); })}>Remember</button></div><div className="cc-pins">{state?.pins?.map(item => <p key={item.id}>{item.text}<button onClick={() => act('forget', () => request('continuity_forget', { event_id: item.id }))}>Forget</button></p>)}</div>
        <hr/><span>SAFE FILE ORGANIZER</span><p>Vesper prepares a reversible plan. Nothing moves before you approve.</p><div className="cc-input"><input value={directory} onChange={e => setDirectory(e.target.value)} placeholder="C:\\Users\\you\\Downloads"/><button onClick={previewOrganize}>Preview</button></div>{organize && <div className="cc-plan"><b>{organize.preview}</b><code>{organize.id}</code><button onClick={commitOrganize}>Approve organize</button></div>}
      </section>
    </div>

    <section className="cc-panel cc-devices"><span>CONNECTED HARDWARE</span><div>{(telemetry.devices?.present || []).slice(0, 30).map((item, i) => <article key={`${item.name}-${i}`}><b>{item.name}</b><small>{item.class} · {item.status}</small></article>)}</div></section>
  </main>;
}

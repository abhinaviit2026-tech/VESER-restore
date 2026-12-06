import { useCallback, useEffect, useRef, useState } from 'react';
import { useVesper } from '../VesperContext.jsx';
import { subscribeEvents } from '../vesperSocket.js';
import './ActionMode.css';

export default function ActionMode() {
  const { request, connected } = useVesper();
  const [context, setContext] = useState(null);
  const [events, setEvents] = useState([]);
  const [flagship, setFlagship] = useState(null);
  const [task, setTask] = useState('');
  const [diagnosis, setDiagnosis] = useState('');
  const [busy, setBusy] = useState(false);
  const [repairCommand, setRepairCommand] = useState('');
  const [repairFile, setRepairFile] = useState('');
  const [meetingTitle, setMeetingTitle] = useState('');
  const [meetingText, setMeetingText] = useState('');
  const [activeMeeting, setActiveMeeting] = useState(null);
  const [liveAlerts, setLiveAlerts] = useState([]);
  const [transcribing, setTranscribing] = useState(false);
  const recognitionRef = useRef(null);
  const [error, setError] = useState('');

  const refresh = useCallback(async () => {
    if (!connected) return;
    try {
      const [ctx, line, suite] = await Promise.all([request('screen_context'), request('action_timeline'), request('flagship_state')]);
      setContext(ctx.context); setEvents(line.events || []); setFlagship(suite.state); setError('');
    } catch (e) { setError(e.message); }
  }, [connected, request]);

  useEffect(() => { refresh(); const timer = setInterval(refresh, 5000); return () => clearInterval(timer); }, [refresh]);
  useEffect(() => subscribeEvents(event => {
    if (event.type === 'proactive_alert' && event.alert) {
      setLiveAlerts(previous => [event.alert, ...previous.filter(item => item.id !== event.alert.id)].slice(0, 5));
    }
  }), []);
  useEffect(() => () => recognitionRef.current?.stop(), []);

  const decide = async (type, id) => {
    try {
      const pending = context?.pending?.find(item => item.id === id);
      const confirmation = type === 'action_approve' && pending?.risk === 'risky'
        ? window.prompt(`Risky action. Type CONFIRM ${id} exactly:`) || '' : '';
      await request(type, { action_id: id, confirmation }); await refresh();
    }
    catch (e) { setError(e.message); }
  };

  const diagnose = async (event) => {
    event.preventDefault(); if (!task.trim()) return; setBusy(true);
    try { const result = await request('diagnose_task', { task }); setDiagnosis(result.text || 'No diagnosis returned.'); setError(''); }
    catch (e) { setError(e.message); } finally { setBusy(false); }
  };

  const toggleProactive = async () => {
    try { await request('proactive_config', { enabled: !flagship?.proactive?.enabled }); await refresh(); }
    catch (e) { setError(e.message); }
  };

  const pairPhone = async () => {
    try { const result = await request('continuity_pair_code'); window.alert(`Phone pairing code: ${result.code}\nValid for 5 minutes.`); }
    catch (e) { setError(e.message); }
  };

  const queueRepair = async () => {
    try {
      await request('repair_propose', { task, command: repairCommand, target_file: repairFile, cwd: '.' });
      setRepairCommand(''); setRepairFile(''); await refresh();
    } catch (e) { setError(e.message); }
  };

  const startMeeting = async () => {
    try { const result = await request('meeting_start', { title: meetingTitle || 'Meeting' }); setActiveMeeting(result.meeting); setMeetingTitle(''); await refresh(); }
    catch (e) { setError(e.message); }
  };

  const addMeetingLine = async () => {
    if (!activeMeeting || !meetingText.trim()) return;
    try { const result = await request('meeting_append', { meeting_id: activeMeeting.id, speaker: 'User', text: meetingText }); setActiveMeeting(result.meeting); setMeetingText(''); }
    catch (e) { setError(e.message); }
  };

  const finishMeeting = async () => {
    try { recognitionRef.current?.stop(); await request('meeting_finish', { meeting_id: activeMeeting.id }); setActiveMeeting(null); setTranscribing(false); await refresh(); }
    catch (e) { setError(e.message); }
  };

  const toggleTranscription = () => {
    if (transcribing) { recognitionRef.current?.stop(); setTranscribing(false); return; }
    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRecognition) { setError('Live transcription is not supported by this browser.'); return; }
    const recognition = new SpeechRecognition(); recognition.continuous = true; recognition.interimResults = true; recognition.lang = 'en-IN';
    recognition.onresult = async event => {
      let interim = '';
      for (let i = event.resultIndex; i < event.results.length; i += 1) {
        const text = event.results[i][0].transcript.trim();
        if (event.results[i].isFinal && text) {
          try { const result = await request('meeting_append', { meeting_id: activeMeeting.id, speaker: 'Live mic', text }); setActiveMeeting(result.meeting); }
          catch (e) { setError(e.message); }
        } else interim += text;
      }
      setMeetingText(interim);
    };
    recognition.onerror = event => { setError(`Transcription: ${event.error}`); setTranscribing(false); };
    recognition.onend = () => setTranscribing(false);
    recognitionRef.current = recognition; recognition.start(); setTranscribing(true);
  };

  return <main className="action-mode">
    <header><div><small>LIVE SCREEN BRAIN</small><h2>Action Mode</h2></div><button onClick={refresh}>Refresh context</button></header>
    {error && <p className="action-error">{error}</p>}
    {liveAlerts.map(alert => <div className="live-alert" key={alert.id}><span>VESPER NOTICED</span><b>{alert.message}</b><button onClick={() => setLiveAlerts(items => items.filter(item => item.id !== alert.id))}>Dismiss</button></div>)}
    <section className="context-grid">
      <article><span>ACTIVE WINDOW</span><strong>{context?.window?.title || (connected ? 'Reading…' : 'Bridge offline')}</strong></article>
      <article><span>PROJECT</span><strong>{context?.project || '—'}</strong></article>
      <article><span>GIT BRANCH</span><strong>{context?.git?.branch || '—'}</strong><em>{context?.git?.changes?.length || 0} changed files</em></article>
      <article><span>LAST STEP</span><strong>{context?.last_step || 'No previous action'}</strong></article>
    </section>
    <section className="diagnose-panel"><h3>Diagnose â†’ approve â†’ fix</h3>
      <form onSubmit={diagnose}><input value={task} onChange={e => setTask(e.target.value)} placeholder="Why is my Android app showing a black screen?"/><button disabled={busy}>{busy ? 'Reading contextâ€¦' : 'Diagnose'}</button></form>
      {diagnosis && <pre>{diagnosis}</pre>}
      <div className="ide-strip"><span>LIKELY FILE</span><b>{context?.ide?.likely_selected_file || 'No recently edited file'}</b><em>{context?.ide?.developer_processes?.length || 0} developer processes</em></div>
      <div className="repair-row"><input value={repairCommand} onChange={e => setRepairCommand(e.target.value)} placeholder="Verification command, e.g. npm test"/><input value={repairFile} onChange={e => setRepairFile(e.target.value)} placeholder="Target file allowed to change"/><button onClick={queueRepair} disabled={!repairCommand || !repairFile}>Queue repair</button></div>
    </section>
    <section className="approval-panel"><h3>Permission queue</h3>
      {!context?.pending?.length && <p>No action is waiting. Read-only screen/project context stays automatic.</p>}
      {context?.pending?.map(item => <div className="approval-card" key={item.id}>
        <div><b>{item.action}</b><span>{item.risk} · {item.id}</span></div>
        <code>{JSON.stringify(item.payload)}</code>
        <nav><button onClick={() => decide('action_reject', item.id)}>Reject</button><button onClick={() => decide('action_approve', item.id)}>Approve</button></nav>
      </div>)}
    </section>
    <section className="timeline"><h3>Undo timeline</h3>{events.map(event => <div key={event.id}>
      <span>{event.action}</span><code>{event.result?.path || (event.result?.exit_code ?? event.status)}</code>
      {event.action === 'edit_file' && <button onClick={() => decide('action_rollback', event.id)}>Rollback</button>}
    </div>)}</section>
    <section className="flagship-grid">
      <article><h3>Proactive mode</h3><p>{flagship?.proactive?.alerts?.length || 0} alerts</p><button onClick={toggleProactive}>{flagship?.proactive?.enabled ? 'Disable' : 'Enable'}</button></article>
      <article><h3>Phone continuity</h3><p>{flagship?.continuity?.devices?.length || 0} paired devices</p><button onClick={pairPhone}>Pair phone</button></article>
      <article className="meeting-card"><h3>Meeting copilot</h3><p>{flagship?.meetings?.length || 0} saved meetings</p>
        {!activeMeeting ? <div className="mini-form"><input value={meetingTitle} onChange={e => setMeetingTitle(e.target.value)} placeholder="Meeting title"/><button onClick={startMeeting}>Start</button></div> : <div className="mini-form"><textarea value={meetingText} onChange={e => setMeetingText(e.target.value)} placeholder="Live transcript or manual action item"/><button onClick={toggleTranscription}>{transcribing ? 'Stop mic' : 'Live mic'}</button><button onClick={addMeetingLine}>Add</button><button onClick={finishMeeting}>Finish</button></div>}
      </article>
      <article><h3>Workflow learning</h3><p>{flagship?.workflows?.skills?.length || 0} learned skills</p><span>Suggests a skill after 3 identical workflows</span></article>
    </section>
  </main>;
}

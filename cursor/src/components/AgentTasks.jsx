import { useEffect, useRef, useState } from 'react';
import { useVesper } from '../VesperContext.jsx';
import { subscribeEvents } from '../vesperSocket.js';
import './AgentTasks.css';

const showCard = task => task.source === 'taskbar' || task.kind !== 'checklist';

const upsert = (items, task) => {
  const exists = items.some((item) => item.id === task.id);
  const next = exists
    ? items.map((item) => item.id === task.id && task.updated_at >= item.updated_at ? { ...item, ...task } : item)
    : [...items, { ...task, justLaunched: true }];
  return next.sort((a, b) => a.created_at - b.created_at).slice(-6);
};

export default function AgentTasks() {
  const { connected, request } = useVesper();
  const [tasks, setTasks] = useState([]);
  const [prompt, setPrompt] = useState('');
  const [sending, setSending] = useState(false);
  const [expanded, setExpanded] = useState(null);
  const [error, setError] = useState('');
  const launchTimers = useRef(new Map());

  useEffect(() => {
    if (!connected) return;
    request('agent_task_list')
      .then((reply) => setTasks(current => (reply.tasks || []).filter(showCard).slice(-6)
        .map(task => current.find(item => item.id === task.id && item.updated_at > task.updated_at) || task)))
      .catch(() => {});
  }, [connected, request]);

  useEffect(() => subscribeEvents((event) => {
    if (event.type !== 'agent_task' || !event.task || !showCard(event.task)) return;
    setTasks((current) => upsert(current, event.task));
    if (event.event === 'created') {
      const oldTimer = launchTimers.current.get(event.task.id);
      if (oldTimer) clearTimeout(oldTimer);
      launchTimers.current.set(event.task.id, setTimeout(() => {
        setTasks((current) => current.map((item) =>
          item.id === event.task.id ? { ...item, justLaunched: false } : item));
        launchTimers.current.delete(event.task.id);
      }, 1100));
    }
  }), []);

  useEffect(() => () => {
    for (const timer of launchTimers.current.values()) clearTimeout(timer);
  }, []);

  const assign = async (event) => {
    event.preventDefault();
    const text = prompt.trim();
    if (!text || sending) return;
    setSending(true);
    setError('');
    try {
      const reply = await request('agent_task_create', { prompt: text });
      if (showCard(reply.task)) setTasks((current) => upsert(current, reply.task));
      setPrompt('');
    } catch (reason) {
      setError(reason.message === 'offline' ? 'Start the VESPER bridge first.' : reason.message);
    } finally {
      setSending(false);
    }
  };

  const dismiss = (id) => {
    setTasks((current) => current.filter((task) => task.id !== id));
    if (expanded === id) setExpanded(null);
  };

  return (
    <div className="agent-task-layer">
      <form className="agent-composer" onSubmit={assign}>
        <span className="agent-composer-icon">✦</span>
        <textarea
          rows={2}
          value={prompt}
          onChange={(event) => setPrompt(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault();
              event.currentTarget.form?.requestSubmit();
            }
          }}
          placeholder="Tell Vesper one task or a list of tasks…"
          aria-label="Background agent task"
        />
        <span className="agent-capacity">3 parallel</span>
        <button disabled={!connected || sending || !prompt.trim()}>{sending ? 'Assigning' : 'Delegate'} <b>↗</b></button>
        {error && <small>{error}</small>}
      </form>

      <div className="agent-task-stack" aria-live="polite">
        {tasks.slice().reverse().map((task, index) => (
          <article
            key={task.id}
            className={`agent-task-card is-${task.status} ${task.justLaunched ? 'is-launching' : ''}`}
            style={{ '--agent-index': index }}
          >
            <div className="agent-card-top">
              <div className="agent-avatar"><span /><i>✦</i></div>
              <div className="agent-card-title"><small>AGENT {task.id.slice(0, 4).toUpperCase()}</small><strong>{task.title}</strong></div>
              {(task.status === 'completed' || task.status === 'failed' || task.status === 'cancelled') &&
                <button className="agent-dismiss" onClick={() => dismiss(task.id)} aria-label="Dismiss task">×</button>}
            </div>

            <div className="agent-step"><i />{task.step || 'Preparing'}</div>
            <div className="agent-progress"><span style={{ width: `${task.progress || 0}%` }} /></div>

            <div className="agent-card-bottom">
              <span className="agent-status"><i />{task.status}</span>
              {task.url && <a href={task.url} target="_blank" rel="noopener noreferrer">Open website</a>}
              {(task.result || task.error) &&
                <button onClick={() => setExpanded(expanded === task.id ? null : task.id)}>
                  {expanded === task.id ? 'Hide' : 'Result'}
                </button>}
            </div>
            {expanded === task.id && <div className="agent-result">
              {task.error || task.result}
              {task.source === 'taskbar' && task.checklist?.length > 0 && <ul>
                {task.checklist.map((step, index) => <li key={index}>
                  {step.title} · {step.status}{step.result && <div>{step.result}</div>}
                </li>)}
              </ul>}
            </div>}
          </article>
        ))}
      </div>
    </div>
  );
}

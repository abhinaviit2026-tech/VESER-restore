import { useEffect, useState } from 'react';
import { subscribeEvents } from '../vesperSocket.js';
import { useVesper } from '../VesperContext.jsx';

export default function BackgroundChecklists() {
  const { connected, request } = useVesper();
  const [tasks, setTasks] = useState({});

  useEffect(() => {
    if (!connected) return;
    let live = true;
    request('agent_task_list').then(({ tasks: saved }) => {
      if (!live) return;
      const checklists = Object.fromEntries((saved || []).filter(task => task.kind === 'checklist')
        .map(task => [task.id, task]));
      setTasks(current => ({ ...checklists, ...current }));
    }).catch(() => {});
    const unsubscribe = subscribeEvents(({ type, task }) => {
      if (type === 'agent_task' && task?.kind === 'checklist') {
        setTasks(current => ({ ...current, [task.id]: task }));
      }
    });
    return () => { live = false; unsubscribe(); };
  }, [connected, request]);

  const entries = Object.values(tasks).sort((a, b) => b.created_at - a.created_at);
  return (
    <section className="instagram-agent-settings" aria-label="Background checklists">
      <div className="instagram-agent-heading"><div><h4>Background checklists</h4></div></div>
      {!entries.length && <p>No background checklists yet.</p>}
      {entries.map(task => (
        <details key={task.id}>
          <summary>{task.title} · {task.status} · {task.progress}%</summary>
          <ol>
            {task.checklist.map((step, index) => (
              <li key={index}><strong>{step.title}</strong> · {step.status}
                {step.result && <div>{step.result}</div>}
              </li>
            ))}
          </ol>
        </details>
      ))}
    </section>
  );
}

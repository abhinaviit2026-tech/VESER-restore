import { useCallback, useEffect, useState } from 'react';
import { useVesper } from '../VesperContext.jsx';
import './WorkspaceBrain.css';

const shortPath = (path = '') => path.length > 86 ? `...${path.slice(-83)}` : path;
const size = value => value > 1073741824 ? `${(value / 1073741824).toFixed(1)} GB` : value > 1048576 ? `${(value / 1048576).toFixed(1)} MB` : `${Math.ceil((value || 0) / 1024)} KB`;

export default function WorkspaceBrain() {
  const { request, connected } = useVesper();
  const [tab, setTab] = useState('files');
  const [query, setQuery] = useState('');
  const [files, setFiles] = useState([]);
  const [projects, setProjects] = useState([]);
  const [duplicates, setDuplicates] = useState([]);
  const [recommendations, setRecommendations] = useState(null);
  const [health, setHealth] = useState(null);
  const [selectedProject, setSelectedProject] = useState('');
  const [operation, setOperation] = useState('move');
  const [source, setSource] = useState('');
  const [destination, setDestination] = useState('');
  const [transaction, setTransaction] = useState(null);
  const [history, setHistory] = useState([]);
  const [status, setStatus] = useState('Waiting for bridge');
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    if (!connected) return;
    try {
      const [recent, projectResult, advice] = await Promise.all([
        request('workspace_recent', { limit: 40 }), request('workspace_projects'), request('workspace_recommendations')
      ]);
      setFiles(recent.files || []); setProjects(projectResult.projects || []); setRecommendations(advice.recommendations || null);
      if (!selectedProject && projectResult.projects?.[0]) setSelectedProject(projectResult.projects[0].project_root);
      setStatus('Workspace intelligence online');
    } catch (error) { setStatus(error.message); }
  }, [connected, request, selectedProject]);

  useEffect(() => { load(); }, [load]);

  const run = async (label, work) => {
    setBusy(true); setStatus(label);
    try { await work(); } catch (error) { setStatus(error.message); } finally { setBusy(false); }
  };

  const search = event => { event.preventDefault(); run('Searching names and file contents...', async () => {
    const result = await request('workspace_search', { query, limit: 80, project: selectedProject || undefined });
    setFiles(result.files || []); setTab('files'); setStatus(`${result.files?.length || 0} matches`);
  }); };

  const scan = () => run('Indexing workspace...', async () => {
    const result = await request('workspace_scan', { max_files: 50000 });
    setStatus(`Indexed ${result.result.indexed} files in ${result.result.seconds}s`); await load();
  });

  const loadDuplicates = () => run('Checking content hashes...', async () => {
    const result = await request('workspace_duplicates', { limit: 100 }); setDuplicates(result.groups || []); setTab('duplicates'); setStatus(`${result.groups?.length || 0} duplicate groups`);
  });

  const inspectProject = project => run('Running project health checks...', async () => {
    setSelectedProject(project); const result = await request('workspace_health', { project }); setHealth(result.health); setTab('health'); setStatus('Health report ready');
  });

  const preview = () => run('Preparing safe preview...', async () => {
    const payload = operation === 'delete' ? { path: source } : operation === 'organize' ? { directory: source } : { src: source, dst: destination };
    const result = await request('workspace_preview', { operation, payload }); setTransaction(result.transaction); setStatus('Preview ready — nothing changed yet');
  });

  const commit = () => run('Applying approved action...', async () => {
    let confirmation = '';
    if (['delete', 'android_mission'].includes(transaction.kind)) {
      confirmation = window.prompt(`Risky action. Type CONFIRM ${transaction.id} exactly:`) || '';
      if (confirmation !== `CONFIRM ${transaction.id}`) throw new Error('Exact confirmation did not match. Nothing was changed.');
    }
    const result = await request('workspace_commit', { transaction_id: transaction.id, confirmation });
    setHistory(items => [result.transaction, ...items]); setTransaction(null); setStatus('Action complete. Undo is available.'); await load();
  });

  const undo = item => run('Rolling action back...', async () => {
    await request('workspace_undo', { transaction_id: item.id }); setHistory(items => items.filter(x => x.id !== item.id)); setStatus('Rollback complete'); await load();
  });

  const mission = project => run('Preparing Android mission...', async () => {
    const plan = await request('workspace_mission_plan', { project });
    const result = await request('workspace_preview', { operation: 'android_mission', payload: { project } });
    setTransaction({ ...result.transaction, plan: plan.plan }); setStatus('Mission preview ready — approve to build');
  });

  return <main className="workspace-brain">
    <header className="wb-header"><div><small>FILE DISCOVERY + INTELLIGENCE</small><h2>Workspace Brain</h2><p>{connected ? status : 'Bridge offline'}</p></div><button disabled={busy || !connected} onClick={scan}>{busy ? 'Working...' : 'Index now'}</button></header>
    <form className="wb-search" onSubmit={search}><input value={query} onChange={e => setQuery(e.target.value)} placeholder="Find by name or meaning — e.g. Gemini routing"/><select value={selectedProject} onChange={e => setSelectedProject(e.target.value)}><option value="">All indexed files</option>{projects.map(p => <option key={p.project_root} value={p.project_root}>{p.project_root.split(/[\\/]/).pop()}</option>)}</select><button>Search</button></form>
    <nav className="wb-tabs"><button className={tab === 'files' ? 'active' : ''} onClick={() => setTab('files')}>Files</button><button className={tab === 'projects' ? 'active' : ''} onClick={() => setTab('projects')}>Projects</button><button className={tab === 'duplicates' ? 'active' : ''} onClick={loadDuplicates}>Duplicates</button><button className={tab === 'health' ? 'active' : ''} onClick={() => setTab('health')}>Health</button><button className={tab === 'actions' ? 'active' : ''} onClick={() => setTab('actions')}>Safe actions</button></nav>
    <section className="wb-body">
      {tab === 'files' && <div className="wb-list">{files.map(file => <article key={file.path}><div><b>{file.name}</b><span title={file.path}>{shortPath(file.path)}</span><p>{file.summary || file.mime || 'Indexed file'}</p></div><em>{size(file.size)}</em><button onClick={() => run('Opening file...', async () => { await request('workspace_open', { path: file.path }); setStatus('Opened'); })}>Open</button></article>)}{!files.length && <div className="wb-empty">Index or search to discover files.</div>}</div>}
      {tab === 'projects' && <div className="wb-projects">{projects.map(project => <article key={project.project_root}><h3>{project.project_root.split(/[\\/]/).pop()}</h3><p>{shortPath(project.project_root)}</p><div><span>{project.files} files</span><span>{size(project.size)}</span></div><footer><button onClick={() => inspectProject(project.project_root)}>Health check</button><button onClick={() => mission(project.project_root)}>Android mission</button><button onClick={() => request('workspace_open', { path: project.project_root })}>Open</button></footer></article>)}</div>}
      {tab === 'duplicates' && <div className="wb-list">{duplicates.map(group => <article key={group.sha256}><div><b>{group.count} identical files</b>{group.paths.map(path => <span key={path}>{shortPath(path)}</span>)}</div><em>{size(group.size * (group.count - 1))} reclaimable</em></article>)}</div>}
      {tab === 'health' && <div className="wb-health">{health ? <><article><span>PROJECT</span><b>{health.project}</b></article><article><span>DETECTED STACK</span><b>{health.scan?.project_type || health.scan?.framework || 'Project'}</b></article><h3>Recommendations</h3>{(health.recommendations || []).map((item, i) => <p key={i}>{typeof item === 'string' ? item : item.message || JSON.stringify(item)}</p>)}</> : <div className="wb-empty">Choose Health check on a project.</div>}{recommendations && <article><span>WORKSPACE SAVINGS</span><b>{size(recommendations.duplicate_waste_bytes)} duplicate data</b><small>{recommendations.large_files?.length || 0} large files tracked</small></article>}</div>}
      {tab === 'actions' && <div className="wb-actions"><h3>Preview → approve → undo</h3><select value={operation} onChange={e => setOperation(e.target.value)}><option value="copy">Copy</option><option value="move">Move</option><option value="rename">Rename</option><option value="delete">Delete to Vesper trash</option><option value="organize">Organize folder</option></select><input value={source} onChange={e => setSource(e.target.value)} placeholder={operation === 'organize' ? 'Folder path' : 'Source path'}/>{!['delete','organize'].includes(operation) && <input value={destination} onChange={e => setDestination(e.target.value)} placeholder="Destination path"/>}<button onClick={preview}>Create preview</button>{history.map(item => <div className="wb-history" key={item.id}><span>{item.kind} complete</span>{item.kind !== 'android_mission' && <button onClick={() => undo(item)}>Undo</button>}</div>)}</div>}
    </section>
    {transaction && <div className="wb-modal"><div><small>APPROVAL REQUIRED</small><h3>{transaction.kind === 'android_mission' ? 'Run Android workspace mission?' : 'Apply this change?'}</h3><p>{transaction.preview}</p>{transaction.plan && <ol>{transaction.plan.steps.map(step => <li key={step}>{step}</li>)}</ol>}<code>{transaction.id}</code><footer><button onClick={() => setTransaction(null)}>Cancel</button><button className="approve" onClick={commit}>Approve & run</button></footer></div></div>}
  </main>;
}

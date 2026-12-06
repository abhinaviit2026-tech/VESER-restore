import { useEffect, useMemo, useState } from 'react';
import { useVesper } from '../VesperContext.jsx';
import BackgroundChecklists from './BackgroundChecklists.jsx';
import './SystemConsole.css';

const GROUPS = [
  {
    id: 'all', title: 'All Features', icon: '⌘', tools: []
  },
  {
    id: 'create', title: 'AI & Creation', icon: '✦',
    tools: [
      ['Build web app', 'build a {description} web app in React', 'Portfolio for a design studio'],
      ['Deep research', 'do deep research about {topic}', 'AI agents for small businesses'],
      ['Research to file', 'research {topic} and save it to Desktop', 'Indian EV market 2026'],
      ['Write code', 'write code for {description}', 'a Python duplicate-file finder'],
      ['Run code', 'run this code: {code}', 'print("Hello from Vesper")'],
      ['AI helper', 'ask {assistant} {question}', 'Claude how to improve this project'],
      ['List built apps', 'show my Vesper apps', ''],
      ['Open latest app', 'open the last built app', ''],
      ['Blender / 3D', 'create a 3D model of {object} in Blender', 'futuristic helmet'],
      ['Self improve', 'add this feature to Vesper: {feature}', 'a daily focus report'],
    ]
  },
  {
    id: 'desktop', title: 'Desktop & Files', icon: '▣',
    tools: [
      ['Open app', 'open {app}', 'Notepad', { launch: 'app' }],
      ['Open website', 'open website {website}', 'youtube.com', { launch: 'website' }],
      ['Open file / folder', 'open {path}', 'C:\\Users\\Public\\Documents', { launch: 'auto' }],
      ['Show launch catalog', 'show launch targets', '', { catalog: true }],
      ['Close app', 'close {app}', 'Notepad'],
      ['Focus mode', 'focus on {app}', 'Cursor'], ['Exit focus', 'focus off', ''],
      ['Split screen', 'open {left} on the left and {right} on the right', 'Chrome | Cursor'],
      ['Mumma finger scan', 'start mumma finger scan', ''],
      ['Mumma 2 fingers', 'mumma two finger mode', ''],
      ['Mumma 3 fingers', 'mumma three finger mode', ''],
      ['Mumma normal', 'mumma normal mode', ''],
      ['Find file', 'find file {name}', 'invoice.pdf'], ['Open file', 'open file {path}', 'C:\\Users\\Public\\Documents'],
      ['Copy file', 'copy file {source} to {destination}', 'source.txt | backup'],
      ['Move file', 'move file {source} to {destination}', 'source.txt | archive'],
      ['Delete file', 'delete file {path}', 'old.tmp'], ['Screenshot', 'take a screenshot', ''],
      ['Volume', 'set volume to {percent} percent', '45'], ['Brightness', 'set brightness to {percent}', '65'],
      ['System status', 'system status', ''], ['Lock PC', 'lock the computer', ''],
    ]
  },
  {
    id: 'connect', title: 'Communication & Web', icon: '◌',
    tools: [
      ['WhatsApp message', 'send a WhatsApp message to {contact} saying {message}', 'Rishu | I will call you soon'],
      ['WhatsApp voice call', 'WhatsApp pe {contact} ko voice call', 'Rishu'],
      ['WhatsApp video call', 'WhatsApp pe {contact} ko video call', 'Rishu'],
      ['Accept WhatsApp call', 'accept incoming WhatsApp call', ''],
      ['WhatsApp files', 'send file {path} to {contact} on WhatsApp', 'report.pdf | Rishu'],
      ['Schedule WhatsApp', 'schedule a WhatsApp message to {contact} at {time} saying {message}', 'Rishu | 7 pm | Meeting confirmed'],
      ['Email', 'send an email to {recipient} about {message}', 'name@example.com | Project update'],
      ['Instagram post', 'post {image} on Instagram with caption {caption}', 'photo.jpg | Built with Vesper'],
      ['Web search', 'search for {query} on Google', 'latest technology news'],
      ['YouTube', 'play {query} on YouTube', 'focus music'],
      ['Media control', '{action} YouTube', 'pause'],
      ['Price compare', 'compare prices of {product}', 'wireless headphones'],
      ['News', 'latest news about {topic}', 'technology'],
      ['Maps', 'find {place} on Google Maps', 'coffee near me'],
    ]
  },
  {
    id: 'automate', title: 'Automation & Memory', icon: '↻',
    tools: [
      ['Parallel tasks', '{first} and also {second}', 'research quantum computing | write a short note'],
      ['Typing mode', 'start typing mode in {app}', 'Notepad'], ['Stop typing', 'stop typing mode', ''],
      ['Background music', 'play {query} in the background', 'lofi beats'], ['Stop background', 'stop background music', ''],
      ['Record workflow', 'start recording workflow', ''], ['Stop workflow', 'stop recording workflow', ''],
      ['Show workflows', 'show my workflows', ''], ['Run workflow', 'run workflow {name}', 'morning setup'],
      ['Remember', 'remember that my {key} is {value}', 'project codename | Vesper'],
      ['Recall', 'what did we talk about {topic}', 'the UI redesign'], ['Mood music', 'I am feeling {mood}', 'focused'],
      ['Agent task', 'agent: {task}', 'research competitors and save a report'],
    ]
  },
  {
    id: 'observe', title: 'Vision, Health & Security', icon: '◎',
    tools: [
      ['Read screen', 'scan my screen and tell me what is open', ''],
      ['Game glitch optimizer', '{game} game glitch kar raha hai', 'current'],
      ['Active window', 'tell me the active window info', ''],
      ['Visual scroll', 'scroll the visible panel {direction}', 'down'],
      ['Visual type', 'type {text} in the focused field', 'Hello from Vesper'],
      ['Safe hotkey', 'press {shortcut} in the active app', 'ctrl+l'],
      ['Summarize screen', 'summarize this screen', ''], ['Click by vision', 'click {element} on screen', 'the blue Continue button'],
      ['Identify object', 'identify this object', ''], ['Expression check', 'check how I look', ''],
      ['Project scan', 'scan this project', ''], ['Find TODOs', 'find all todos', ''],
      ['Dev doctor', 'diagnose dev environment', ''], ['Startup diagnosis', 'why is startup slow', ''],
      ['Repair Vesper', 'fix yourself: {problem}', 'the feature that is failing'],
      ['Gesture control', 'start gesture control', ''], ['Security status', 'check Vesper security status', ''],
    ]
  }
];

function fillTemplate(template, raw) {
  const values = raw.split('|').map((v) => v.trim());
  let index = 0;
  return template.replace(/\{[^}]+\}/g, () => values[index++] || '').replace(/\s+/g, ' ').trim();
}

export default function SystemConsole({ initialGroup = 'create', onIntegrations }) {
  const { send, request, connected } = useVesper();
  const [groupId, setGroupId] = useState(initialGroup);
  const [search, setSearch] = useState('');
  const [selected, setSelected] = useState(null);
  const [values, setValues] = useState({});
  const [custom, setCustom] = useState('');
  const [running, setRunning] = useState(false);
  const [result, setResult] = useState('');
  const [catalogTools, setCatalogTools] = useState([]);
  const [instagramName, setInstagramName] = useState('');
  const [instagramNickname, setInstagramNickname] = useState('');
  const [instagramNicknames, setInstagramNicknames] = useState({});
  const [instagramContacts, setInstagramContacts] = useState([]);
  const [instagramJobs, setInstagramJobs] = useState([]);
  const [instagramError, setInstagramError] = useState('');
  const [whatsapp, setWhatsapp] = useState({ contacts: [], nicknames: [] });
  const [whatsappContact, setWhatsappContact] = useState('');
  const [whatsappNickname, setWhatsappNickname] = useState('');
  const [whatsappError, setWhatsappError] = useState('');
  const [whatsappRefreshing, setWhatsappRefreshing] = useState(false);
  const [whatsappSaving, setWhatsappSaving] = useState(false);
  const group = GROUPS.find((item) => item.id === groupId) || GROUPS[0];
  const tools = useMemo(() => {
    const source = groupId === 'all' ? catalogTools : group.tools;
    return source.filter((tool) => tool.slice(0, 3).join(' ').toLowerCase().includes(search.toLowerCase()));
  }, [group, groupId, catalogTools, search]);

  useEffect(() => {
    if (!connected) { setCatalogTools([]); return; }
    Promise.all([request('capability_state'), request('tools_list'), request('launch_catalog')])
      .then(([capabilityReply, toolReply, launchReply]) => {
        const merged = new Map();
        for (const tool of capabilityReply.state?.tools || []) {
          merged.set(tool.name, [
            tool.name, tool.description || 'Vesper capability', tool.source || 'local',
            { feature: true }
          ]);
        }
        for (const tool of toolReply.tools || []) {
          merged.set(tool.name, [
            tool.name, tool.description || 'VesperOS connector tool',
            `${tool.connector || 'connector'} · ${tool.params?.length || 0} parameters`,
            { feature: true, connector: tool.connector }
          ]);
        }
        const launchCount = (launchReply.apps?.length || 0)
          + (launchReply.websites?.length || 0) + (launchReply.folders?.length || 0);
        merged.set('desktop.launch_catalog', [
          'desktop.launch_catalog', 'Apps, websites, URLs, files and folders Vesper can open',
          `${launchCount} direct aliases`, { catalog: true }
        ]);
        setCatalogTools([...merged.values()].sort((a, b) => a[0].localeCompare(b[0])));
      })
      .catch(() => setCatalogTools([]));
  }, [connected, request]);

  useEffect(() => {
    if (!connected || groupId !== 'automate') return undefined;
    let live = true;
    const refresh = () => request('instagram_agent_state')
      .then((reply) => {
        if (!live) return;
        setInstagramContacts(reply.contacts || []);
        setInstagramNicknames(reply.nicknames || {});
        setInstagramJobs(reply.jobs || []);
      })
      .catch((error) => { if (live) setInstagramError(error.message); });
    refresh();
    const timer = setInterval(refresh, 5000);
    return () => { live = false; clearInterval(timer); };
  }, [connected, groupId, request]);

  const instagramAction = async (type, payload = {}) => {
    if (!connected) { setInstagramError('Start VESPER first.'); return; }
    setInstagramError('');
    try {
      const reply = await request(type, payload);
      setInstagramContacts(reply.contacts || []);
      setInstagramNicknames(reply.nicknames || {});
      setInstagramJobs(reply.jobs || []);
      if (type === 'instagram_agent_add_contact') {
        setInstagramName('');
        setInstagramNickname('');
      }
    } catch (error) { setInstagramError(error.message); }
  };

  useEffect(() => {
    if (!connected || groupId !== 'automate') return;
    request('whatsapp_contacts').then(setWhatsapp).catch(error => setWhatsappError(error.message));
  }, [connected, groupId, request]);

  const saveWhatsappNickname = async event => {
    event.preventDefault();
    setWhatsappError('');
    setWhatsappSaving(true);
    try {
      setWhatsapp(await request('whatsapp_save_contact', {
        contact: whatsappContact, nickname: whatsappNickname,
      }));
      setWhatsappNickname('');
    } catch (error) { setWhatsappError(error.message); }
    finally { setWhatsappSaving(false); }
  };

  const refreshWhatsappContacts = async () => {
    setWhatsappError('');
    setWhatsappRefreshing(true);
    try { setWhatsapp(await request('whatsapp_refresh_contacts')); }
    catch (error) { setWhatsappError(error.message); }
    finally { setWhatsappRefreshing(false); }
  };

  const run = async (command) => {
    if (!command) return;
    if (!connected) { setResult('Bridge offline. Start Vesper first.'); return; }
    if (running) return;
    if (/^(shutdown|restart|reboot|delete file)/i.test(command) && !window.confirm(`Run this system action?\n\n${command}`)) return;
    setRunning(true); setResult(`Running: ${command}`);
    try { setResult(await send(command) || 'Done.'); }
    catch (error) { setResult(error.message === 'offline' ? 'Bridge offline. Start vesper_bridge.py first.' : error.message); }
    finally { setRunning(false); }
  };

  const launch = async (target, preferredKind = 'auto') => {
    if (!target?.trim()) {
      setResult(`Enter ${preferredKind === 'website' ? 'a website' : 'an app, URL, file or folder'} first.`);
      return;
    }
    if (!connected) { setResult('Bridge offline. Start Vesper first.'); return; }
    setRunning(true); setResult(`Opening: ${target}`);
    try {
      const reply = await request('launch_target', {
        target: target.trim(), preferred_kind: preferredKind
      });
      setResult(reply.message || `${target} opened.`);
    } catch (error) {
      setResult(`Open failed: ${error.message}`);
    } finally { setRunning(false); }
  };

  const showLaunchCatalog = async () => {
    if (!connected) { setResult('Bridge offline. Start Vesper first.'); return; }
    setRunning(true);
    try {
      const reply = await request('launch_catalog');
      setResult([
        `Apps (${reply.apps?.length || 0}): ${(reply.apps || []).join(', ')}`,
        `Websites (${reply.websites?.length || 0}): ${(reply.websites || []).join(', ')}`,
        `Folders (${reply.folders?.length || 0}): ${(reply.folders || []).join(', ')}`,
        'Any valid URL, existing file path, folder path, and discovered Start Menu app is also supported.'
      ].join('\n\n'));
    } catch (error) { setResult(error.message); }
    finally { setRunning(false); }
  };

  const choose = (tool) => {
    if (tool[3]?.catalog) { showLaunchCatalog(); return; }
    if (tool[3]?.feature) {
      setCustom(tool[3]?.connector ? `Use ${tool[0]} to ` : `${tool[0].replaceAll('_', ' ')} `);
      setResult(`${tool[0]} · ${tool[1]}\nSource: ${tool[2]}`);
      return;
    }
    if (!tool[1].includes('{')) { run(tool[1]); return; }
    setSelected(tool); setValues((old) => ({ ...old, [tool[0]]: old[tool[0]] ?? tool[2] }));
  };

  return (
    <section className="system-console">
      <header className="system-head">
        <div><span className="system-kicker">VESPER.PY · FULL SYSTEM</span><h2>Command Center</h2></div>
        <span className={`system-online ${connected ? 'live' : ''}`}>{connected ? '● Backend online' : '○ Bridge offline'}</span>
      </header>
      <div className="system-layout">
        <nav className="system-nav">
          {GROUPS.map((item) => <button className={item.id === groupId ? 'active' : ''} key={item.id} onClick={() => { setGroupId(item.id); setSelected(null); }}><b>{item.icon}</b><span>{item.title}</span></button>)}
          <button onClick={onIntegrations}><b>⌘</b><span>MCP Integrations</span></button>
        </nav>
        <main className="system-main">
          <div className="system-toolbar"><div><h3>{group.title}</h3><p>{tools.length} {groupId === 'all' ? 'live catalog entries' : 'real Vesper capabilities'}</p></div><input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search features…" /></div>
          {groupId === 'observe' && <BackgroundChecklists />}
          {groupId === 'automate' && <section className="instagram-agent-settings">
            <div className="instagram-agent-heading"><div><span>INSTAGRAM · GEMINI LIVE</span><h4>Instagram contacts and nicknames</h4><p>Save an exact @username and an optional spoken nickname. Activate each chat you want Vesper to monitor.</p></div></div>
            <form onSubmit={(event) => { event.preventDefault(); instagramAction('instagram_agent_add_contact', { username: instagramName, nickname: instagramNickname }); }}>
              <label htmlFor="instagram-agent-username">Instagram username</label>
              <div><input id="instagram-agent-username" value={instagramName} onChange={(event) => setInstagramName(event.target.value)} placeholder="@username" autoComplete="off" /><input id="instagram-agent-nickname" aria-label="Instagram nickname" value={instagramNickname} onChange={(event) => setInstagramNickname(event.target.value)} placeholder="Nickname (optional)" maxLength={80} /><button disabled={!connected || !instagramName.trim()}>Save Instagram contact</button></div>
            </form>
            <div className="instagram-agent-contacts">
              {instagramContacts.length === 0 && <p>No contacts saved yet.</p>}
              {instagramContacts.map((username) => {
                const latest = instagramJobs.find((item) => item.recipient === username);
                const job = instagramJobs.find((item) => item.recipient === username && ['running', 'queued'].includes(item.status));
                return <div className="instagram-agent-contact" key={username}>
                  <div><strong>@{username}</strong><small>{instagramNicknames[username]?.join(' · ')}</small><small>{job?.progress || (latest?.status === 'failed' ? latest.progress : 'Agent idle')}</small></div>
                  <button type="button" onClick={() => { setInstagramName(username); setInstagramNickname(''); document.getElementById('instagram-agent-nickname')?.focus(); }}>Add nickname</button>
                  <button onClick={() => instagramAction(job ? 'instagram_agent_stop' : 'instagram_agent_start', { username })}>{job ? 'Stop' : 'Activate'}</button>
                  <button className="instagram-agent-remove" onClick={() => instagramAction('instagram_agent_remove_contact', { username })}>Remove</button>
                </div>;
              })}
            </div>
            {instagramError && <p className="instagram-agent-error">{instagramError}</p>}
          </section>}
          {groupId === 'automate' && <section className="instagram-agent-settings">
            <div className="instagram-agent-heading"><div><h4>WhatsApp contacts and nicknames</h4><p>Enter the exact chat name or pick a saved chat. A nickname is optional.</p></div>
              <button disabled={!connected || whatsappRefreshing} onClick={refreshWhatsappContacts}>{whatsappRefreshing ? 'Refreshing…' : 'Refresh contacts'}</button>
            </div>
            <form onSubmit={saveWhatsappNickname}>
              <label htmlFor="whatsapp-contact">WhatsApp contact or chat name</label>
              <div>
                <input id="whatsapp-contact" list="vesper-whatsapp-contacts" value={whatsappContact} onChange={event => setWhatsappContact(event.target.value)} placeholder="Contact name" autoComplete="off" />
                <datalist id="vesper-whatsapp-contacts">{whatsapp.contacts.map(name => <option key={name} value={name} />)}</datalist>
                <input aria-label="WhatsApp nickname" value={whatsappNickname} onChange={event => setWhatsappNickname(event.target.value)} placeholder="Nickname" maxLength={80} />
                <button disabled={!connected || !whatsappContact.trim() || whatsappSaving}>{whatsappSaving ? 'Saving…' : 'Save WhatsApp contact'}</button>
              </div>
            </form>
            {whatsapp.nicknames.map(({ nickname, contact }) => <p key={nickname}>{nickname} → {contact}</p>)}
            {whatsappError && <p className="instagram-agent-error" role="alert">{whatsappError}</p>}
          </section>}
          <div className="tool-grid">
            {tools.map((tool) => <button key={tool[0]} onClick={() => choose(tool)}><span>{tool[0]}</span><small>{tool[1].replace(/\{([^}]+)\}/g, '$1')}</small></button>)}
          </div>
          <div className="command-bar"><input value={custom} onChange={(e) => setCustom(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && run(custom)} placeholder="Or tell Vesper anything…" /><button disabled={!connected || running || !custom.trim()} onClick={() => run(custom)}>{running ? 'Running…' : 'Run'}</button></div>
          {result && <pre className="system-result">{result}</pre>}
        </main>
      </div>
      {selected && <div className="tool-modal" onMouseDown={() => setSelected(null)}><form onSubmit={(e) => {
        e.preventDefault();
        const raw = values[selected[0]] || '';
        if (selected[3]?.launch) launch(raw, selected[3].launch);
        else run(fillTemplate(selected[1], raw));
        setSelected(null);
      }} onMouseDown={(e) => e.stopPropagation()}><span>VESPER ACTION</span><h3>{selected[0]}</h3><p>{selected[1]}</p><label>Values <small>Separate multiple values with |</small></label><input autoFocus value={values[selected[0]] || ''} onChange={(e) => setValues({ ...values, [selected[0]]: e.target.value })} /><div><button type="button" onClick={() => setSelected(null)}>Cancel</button><button type="submit" disabled={!connected}>Run action</button></div></form></div>}
    </section>
  );
}

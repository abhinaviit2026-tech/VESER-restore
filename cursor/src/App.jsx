import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react';
import SaarthiVisual from './features/saarthi/SaarthiVisual.jsx';
import NexiaVisual from './features/nexia/NexiaVisual.jsx';
import { playStartupAudio } from './features/startupAudio.js';
import SwiggyPanel from './features/swiggy/SwiggyPanel.jsx';
import Dock from './components/Dock.jsx';
import MagicBento from './components/MagicBento.jsx';
import LightRays from './components/LightRays.jsx';
import LiquidEther from './components/LiquidEther.jsx';
import Hyperspeed from './components/Hyperspeed.jsx';
import ChatPage from './components/ChatPage.jsx';
import IntegrationHub from './components/IntegrationHub.jsx';
import AgentTasks from './components/AgentTasks.jsx';
import ActionMode from './components/ActionMode.jsx';
import WorkspaceBrain from './components/WorkspaceBrain.jsx';
import SystemConsole from './components/SystemConsole.jsx';
import GameLibrary from './components/GameLibrary.jsx';
import ContinuityCore from './components/ContinuityCore.jsx';
import ProductComparePanel from './components/ProductComparePanel.jsx';
import DesignForgeWorkspace from './features/designforge/DesignForgeWorkspace.jsx';
import { subscribeEvents } from './vesperSocket.js';
import { useVesper } from './VesperContext.jsx';
import './App.css';

const ARStudio = lazy(() => import('./features/ar/ARStudio.jsx'));
const Atlas = lazy(() => import('./features/atlas/Atlas.jsx'));

/* Simple inline SVG icons for the dock */
const ico = {
  home: (
    <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="#fff" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <path d="M3 10.5 12 3l9 7.5" /><path d="M5 9.5V21h14V9.5" />
    </svg>
  ),
  search: (
    <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="#fff" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <circle cx="11" cy="11" r="7" /><path d="m21 21-4.3-4.3" />
    </svg>
  ),
  map: (
    <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="#fff" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <path d="m3 5 6-2 6 2 6-2v16l-6 2-6-2-6 2V5Z"/><path d="M9 3v16M15 5v16"/><circle cx="12" cy="11" r="1.5"/>
    </svg>
  ),
  chat: (
    <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="#fff" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <path d="M21 11.5a8.38 8.38 0 0 1-9 8.5 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.2A8.38 8.38 0 0 1 4 11.5 8.5 8.5 0 0 1 12.5 3 8.5 8.5 0 0 1 21 11.5Z" />
    </svg>
  ),
  work: (
    <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="#fff" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <rect x="2" y="7" width="20" height="14" rx="2" /><path d="M8 7V5a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2" /><path d="M2 13h20" />
    </svg>
  ),
  folder: (
    <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="#fff" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <path d="M3 6.5A2.5 2.5 0 0 1 5.5 4H10l2 2h6.5A2.5 2.5 0 0 1 21 8.5v8A2.5 2.5 0 0 1 18.5 19h-13A2.5 2.5 0 0 1 3 16.5Z"/><path d="M3 9h18"/>
    </svg>
  ),
  game: (
    <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="#fff" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <path d="M8.5 8h7a5.5 5.5 0 0 1 5.2 7.3l-1 2.8a2.2 2.2 0 0 1-3.7.8l-2-2h-4l-2 2a2.2 2.2 0 0 1-3.7-.8l-1-2.8A5.5 5.5 0 0 1 8.5 8Z"/><path d="M7 11v4M5 13h4M16.5 12h.01M18.5 14h.01"/>
    </svg>
  ),
  ar: (
    <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="#fff" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
      <path d="M8 3H4a1 1 0 0 0-1 1v4M16 3h4a1 1 0 0 1 1 1v4M8 21H4a1 1 0 0 1-1-1v-4M16 21h4a1 1 0 0 0 1-1v-4"/>
      <circle cx="12" cy="7" r="2"/><path d="M8.5 17v-3.3A3.5 3.5 0 0 1 12 10.2a3.5 3.5 0 0 1 3.5 3.5V17M10 14h4"/>
    </svg>
  ),
  settings: (
    <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="#fff" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <circle cx="12" cy="12" r="3" /><path d="M19.4 15a1.6 1.6 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.6 1.6 0 0 0-2.7.7 1.6 1.6 0 0 1-3.2 0 1.6 1.6 0 0 0-2.7-.7l-.1.1A2 2 0 1 1 3.6 17l.1-.1a1.6 1.6 0 0 0-1.1-2.7 1.6 1.6 0 0 1 0-3.2 1.6 1.6 0 0 0 1.1-2.7l-.1-.1A2 2 0 1 1 6.4 5.4l.1.1a1.6 1.6 0 0 0 2.7-.7 1.6 1.6 0 0 1 3.2 0 1.6 1.6 0 0 0 2.7.7l.1-.1A2 2 0 1 1 20.4 7l-.1.1a1.6 1.6 0 0 0 .7 2.7 1.6 1.6 0 0 1 0 3.2 1.6 1.6 0 0 0-1.6 2Z" />
    </svg>
  )
};

const ZOOM_IN_MS = 420;
const VOICE_STORAGE_KEY = 'vesper.voiceOutput';

function cachedVoiceOutput() {
  const output = window.localStorage.getItem(VOICE_STORAGE_KEY);
  return ['gemini', 'fish', 'sapi'].includes(output) ? output : 'fish';
}

export default function App() {
  const [view, setView] = useState('home');
  const [transition, setTransition] = useState('');
  // Which Work bento card launched the Hyperspeed page (for the title overlay)
  const [hyperCard, setHyperCard] = useState(null);
  const [systemGroup, setSystemGroup] = useState('create');
  const [designForgeJob, setDesignForgeJob] = useState(null);
  const [continuityRecap, setContinuityRecap] = useState(null);
  const [capabilityNotice, setCapabilityNotice] = useState('');
  const [shopComparison, setShopComparison] = useState(null);
  const [socialSession, setSocialSession] = useState(null);
  const [webSources, setWebSources] = useState(null);
  const [workNotices, setWorkNotices] = useState([]);
  const noticeSequence = useRef(0);
  const [powerState, setPowerState] = useState('');
  const [powerError, setPowerError] = useState('');
  const [voiceOutput, setVoiceOutput] = useState(cachedVoiceOutput);
  const [voiceSettingsReady, setVoiceSettingsReady] = useState(false);
  const [voiceSettingsError, setVoiceSettingsError] = useState('');
  const [wakeId, setWakeId] = useState(null);
  const [visualReady, setVisualReady] = useState(false);
  const [shopping, setShopping] = useState(null);
  const activeWake = useRef(null);
  const startupAudio = useRef(null);

  const powerOff = async (sleep = false) => {
    setPowerState('stopping');
    setPowerError('');
    try {
      const response = await fetch('/__vesper/shutdown', {
        method: 'POST',
        headers: { 'X-Vesper-Action': sleep ? 'sleep' : 'shutdown' },
      });
      const result = await response.json();
      if (!response.ok || !result.ok) throw new Error(result.error || 'Could not stop Vesper.');
      setPowerState(sleep ? 'sleeping' : 'offline');
    } catch (error) {
      setPowerState('');
      setPowerError(error instanceof SyntaxError ? 'Vesper launcher is unavailable.' : error.message);
    }
  };

  useEffect(() => {
    const timers = new Set();
    const unsubscribe = subscribeEvents((event) => {
      if (event.type === 'designforge_open' && event.job) setDesignForgeJob(event.job);
      if (event.type === 'continuity_recap' && event.recap?.last_session?.length) setContinuityRecap(event.recap);
      if (event.type === 'capability_update' && event.message) setCapabilityNotice(event.message);
      if (event.type === 'shop_comparison') setShopComparison(event);
      if (event.type === 'shopping_state') {
        setShopping(event.shopping);
        if (event.shopping.event === 'shopping.session.started') {
          setView('home');
          setTransition('');
        }
      }
      if (event.type === 'social_chat_session') setSocialSession(event);
      if (event.type === 'web_sources') setWebSources(event);
      if (event.type === 'notification' && (event.scope === 'work' ||
        ['Work started', 'Work complete', 'Work needs attention'].includes(event.title))) {
        const id = ++noticeSequence.current;
        setWorkNotices(items => [...items, { ...event, id }].slice(-4));
        const timer = setTimeout(() => {
          timers.delete(timer);
          setWorkNotices(items => items.filter(item => item.id !== id));
        }, 6500);
        timers.add(timer);
      }
    });
    return () => {
      unsubscribe();
      for (const timer of timers) clearTimeout(timer);
    };
  }, []);

  // Live state from the Python bridge (voice loop mirror). Drives the avatar and
  // the boot/loading screen. Falls back to sensible idle values when offline.
  const { state: vState, amplitude, status, connected, request, send: vesperSend } = useVesper();
  const VoiceVisual = voiceOutput === 'gemini' ? NexiaVisual : SaarthiVisual;

  useEffect(() => {
    if (connected) request('swiggy', { action: 'status' }).then(reply => {
      setShopping(current => (current?.revision || 0) > (reply.shopping?.revision || 0) ? current : reply.shopping);
    }).catch(() => {});
  }, [connected, request]);

  useEffect(() => {
    let current = true;
    window.vesperStartupProfile?.then(output => {
      if (current && !window.localStorage.getItem(VOICE_STORAGE_KEY) && ['gemini', 'sapi'].includes(output)) {
        setVoiceOutput(output);
      }
    });
    return () => { current = false; };
  }, []);

  useEffect(() => {
    const events = new EventSource('/__vesper/wake');
    let pending = null;
    const onVisible = () => {
      if (!pending || pending === activeWake.current || document.hidden) return;
      activeWake.current = pending;
      setVisualReady(false);
      setWakeId(pending);
      setPowerState('');
      setView('home');
      setTransition('');
    };
    events.onmessage = event => {
      pending = JSON.parse(event.data);
      onVisible();
    };
    document.addEventListener('visibilitychange', onVisible);
    return () => {
      events.close();
      document.removeEventListener('visibilitychange', onVisible);
    };
  }, []);

  const onIntroStart = useCallback((id, visual, startedAt) => {
    function play() {
      if (id !== activeWake.current || startupAudio.current?.id === id) return;
      startupAudio.current?.cancel();
      startupAudio.current = { id, ...playStartupAudio(visual, startedAt) };
    }
    if (id || !window.vesperStartupProfile) {
      play();
    } else {
      window.vesperStartupProfile.then(output => {
        if ((output === 'gemini') === (visual === 'nexia')) play();
      });
    }
  }, []);

  const onIntroComplete = useCallback(async id => {
    if (!id && !activeWake.current) setVisualReady(true);
    if (!id || id !== activeWake.current) return;
    setVisualReady(true);
    if (startupAudio.current?.id === id) await startupAudio.current.done;
    if (id !== activeWake.current) return;
    try {
      await fetch(`/__vesper/wake?id=${encodeURIComponent(id)}`, { method: 'POST' });
    } catch (error) {
      console.warn('VESPER wake animation acknowledgment failed:', error);
    } finally {
      if (id === activeWake.current) setWakeId(null);
    }
  }, []);

  useEffect(() => {
    if (!connected) {
      setVoiceSettingsReady(false);
      return undefined;
    }
    let current = true;
    request('voice_settings').then(({ output }) => {
      if (!current) return;
      setVoiceOutput(output);
      window.localStorage.setItem(VOICE_STORAGE_KEY, output);
      setVoiceSettingsReady(true);
      setVoiceSettingsError('');
    }).catch(error => {
      if (current) setVoiceSettingsError(`Voice settings could not load: ${error.message}`);
    });
    return () => { current = false; };
  }, [connected, request]);

  async function changeVoiceOutput(output) {
    const previous = voiceOutput;
    setVoiceOutput(output);
    try {
      const settings = await request('voice_settings', { output });
      setVoiceOutput(settings.output);
      window.localStorage.setItem(VOICE_STORAGE_KEY, settings.output);
    } catch (error) {
      setVoiceOutput(previous);
      throw error;
    }
  }
  const showBoot = connected && vState === 'booting';
  const microphoneError = status?.toLowerCase().includes('microphone');
  const voiceAuthorizationError = status?.startsWith('Gemini Live authorization failed');

  const toggleLiveVoice = async () => {
    if (!connected) return;
    try {
      await request(vState === 'idle' ? 'start' : 'stop',
        vState === 'idle' ? { mode: 'live' } : {});
    } catch (error) {
      console.warn('VESPER voice toggle failed:', error);
    }
  };

  // open a page; from home it plays the fast zoom into the avatar first
  const open = (target) => {
    if (target === 'ar') return;
    if (transition || view === target) return;
    if (view === 'home') {
      setTransition('in');
      setTimeout(() => {
        setView(target);
        setTransition('');
      }, ZOOM_IN_MS);
    } else {
      setView(target);
    }
  };

  const goHome = () => {
    if (transition || view === 'home') return;
    setView('home');
  };

  const dockItems = [
    { icon: ico.home, label: 'Home', onClick: goHome },
    { icon: ico.search, label: 'Screen Brain', onClick: () => open('action') },
    { icon: ico.map, label: 'Atlas Maps', onClick: () => open('atlas') },
    { icon: ico.ar, label: 'AR Forge', disabled: true },
    { icon: ico.folder, label: 'Workspace Brain', onClick: () => open('workspace') },
    { icon: ico.game, label: 'Game Library', onClick: () => open('games') },
    { icon: ico.chat, label: 'Chat', onClick: () => open('chat') },
    { icon: ico.work, label: 'Work', onClick: () => open('work') },
    { icon: ico.settings, label: 'Settings', onClick: () => open('settings') }
  ];

  const homeMotion = transition === 'in' ? 'home--zoom' : '';

  return (
    <div className="page">
      <div className={`home-scene ${view === 'home' ? homeMotion : 'home-scene--hidden'}`}
        inert={view !== 'home'} aria-hidden={view !== 'home'}>
        <VoiceVisual
          voiceState={connected ? vState : 'idle'}
          amplitude={connected ? amplitude : 0}
          onActivate={view === 'home' && !showBoot && !wakeId ? toggleLiveVoice : undefined}
          replayId={wakeId}
          onIntroStart={onIntroStart}
          onIntroComplete={onIntroComplete}
          preview={view !== 'home' && !wakeId}
        />
      </div>
      {view === 'home' && (
        <div
          className={`home ${homeMotion}`}
        >
          <h1 className="wordmark">VESPER</h1>
          {(microphoneError || voiceAuthorizationError) && (
            <p className="home-voice-error" role="alert">
              {status} {microphoneError
                ? 'Check Windows microphone permissions and select an active input.'
                : 'Update GEMINI_API_KEY in the local Vesper UI/.env file.'}
            </p>
          )}

          {/* Long jobs launched from the home screen and continue in parallel while
              the main VESPER voice/chat session remains available. */}
          <AgentTasks />
          {continuityRecap && (
            <aside className="home-recap">
              <span>WELCOME BACK · I REMEMBER</span>
              <b>{continuityRecap.last_session.slice(-1)[0]?.text}</b>
              <p>{continuityRecap.unfinished?.length || 0} unresolved threads from earlier sessions.</p>
              <div><button onClick={() => { setContinuityRecap(null); open('settings'); }}>Open memory</button><button onClick={() => setContinuityRecap(null)}>Dismiss</button></div>
            </aside>
          )}
          {capabilityNotice && !continuityRecap && (
            <aside className="home-recap">
              <span>VESPER SELF-UPDATE</span><b>{capabilityNotice}</b>
              <p>I verified this change against my own source and tool catalog.</p>
              <div><button onClick={() => { setCapabilityNotice(''); open('settings'); }}>Open self-model</button><button onClick={() => setCapabilityNotice('')}>Dismiss</button></div>
            </aside>
          )}
        </div>
      )}

      {/* Boot / loading screen — mirrors Kokoro load + startup suite. Shown only
          when connected to the backend, so an offline UI never gets stuck here. */}
      {showBoot && (
        <div className="boot-overlay">
          <p className="boot-status">{status || 'Waking up…'}</p>
        </div>
      )}
      {shopping?.active && <SwiggyPanel session={shopping} close={() => {
        request('swiggy', { action: 'close' }).catch(() => setShopping(null));
      }} />}

      {view === 'work' && (
        <div className="work">
          {/* LightRays background */}
          <div className="work-bg">
            <LightRays
              raysOrigin="top-center"
              raysColor="#8b5cff"
              raysSpeed={1}
              lightSpread={1}
              rayLength={2}
              followMouse={true}
              mouseInfluence={0.1}
            />
          </div>

          <div className="work-inner">
            <h2 className="work-title">WORK</h2>
            <MagicBento
              textAutoHide={true}
              enableStars={true}
              enableSpotlight={true}
              enableBorderGlow={true}
              enableTilt={false}
              clickEffect={true}
              enableMagnetism={true}
              spotlightRadius={300}
              particleCount={12}
              glowColor="132, 0, 255"
              onCardClick={(card) => {
                if (card.label === 'Connectivity') {
                  open('integrations');
                  return;
                }
                const groups = { Create: 'create', Desktop: 'desktop', Connect: 'connect', Automate: 'automate', Observe: 'observe' };
                setHyperCard(card);
                setSystemGroup(groups[card.label] || 'create');
                open('system');
              }}
            />
          </div>
        </div>
      )}

      {view === 'hyper' && (
        <div className="hyper">
          {/* Hyperspeed fills the viewport; click anywhere / the dock to leave */}
          <div className="hyper-bg">
            <Hyperspeed />
          </div>
          <div className="hyper-inner">
            <h2 className="hyper-title">{hyperCard?.title || 'HYPERSPEED'}</h2>
            <button className="hyper-back" onClick={() => open('work')}>← Back to Work</button>
          </div>
        </div>
      )}

      {view === 'settings' && (
        <ContinuityCore voiceSettings={{
          output: voiceOutput,
          ready: voiceSettingsReady,
          loadError: voiceSettingsError,
          onChange: changeVoiceOutput,
          visual: <VoiceVisual preview />,
          onSleep: () => powerOff(true),
          powerState,
        }} />
      )}

      {view === 'system' && <SystemConsole key={systemGroup} initialGroup={systemGroup}
        onIntegrations={() => open('integrations')} />}

      {view === 'chat' && <ChatPage />}

      {view === 'action' && <ActionMode />}
      {view === 'atlas' && <Suspense fallback={<div className="ar-loading">Opening Atlas…</div>}><Atlas /></Suspense>}

      {view === 'ar' && (
        <Suspense fallback={<div className="ar-loading">Initializing spatial engine…</div>}>
          <ARStudio />
        </Suspense>
      )}

      {view === 'workspace' && <WorkspaceBrain />}

      {view === 'games' && <GameLibrary />}

      {view === 'integrations' && <IntegrationHub onBack={() => open('work')} />}

      {designForgeJob && (
        <DesignForgeWorkspace initialJob={designForgeJob} onClose={() => setDesignForgeJob(null)} />
      )}

      <ProductComparePanel
        comparison={shopComparison}
        onClose={() => setShopComparison(null)}
        onRefine={(feedback) => vesperSend(feedback)}
        voiceState={vState}
        amplitude={amplitude}
        onVoice={toggleLiveVoice}
      />

      {socialSession && !socialWidget && (
        <aside className="social-session-panel">
          <div className="social-session-head">
            <span>{socialSession.platform} · {socialSession.status}</span>
            <button onClick={() => setSocialSession(null)} aria-label="Close conversation report">×</button>
          </div>
          <b>{socialSession.contact}</b>
          <p>{socialSession.status === 'waiting'
            ? 'Waiting for their next message…'
            : socialSession.status === 'needs_owner'
              ? (socialSession.owner_question || 'Your answer is required before replying.')
            : `${socialSession.exchange_count || 0} message exchanges`}</p>
          {socialSession.last_received && !socialSession.exchanges?.length && (
            <div className="social-session-log">
              <div><small>Last loaded from {socialSession.contact}</small><p>{socialSession.last_received}</p></div>
            </div>
          )}
          {!!socialSession.exchanges?.length && (
            <div className="social-session-log">
              {socialSession.exchanges.slice(-4).map((item, index) => (
                <div key={`${item.at}-${index}`}>
                  <small>{socialSession.contact}</small><p>{item.incoming}</p>
                  <small>You · via VESPER</small><p>{item.reply}</p>
                </div>
              ))}
            </div>
          )}
        </aside>
      )}

      {/* Icon dock — present on every page; shrinks on the chat page, grows back on hover */}
      {visualReady && (!wakeId || connected) && !showBoot && <div className={`dock-wrap ${view === 'chat' || view === 'integrations' || view === 'ar' ? 'dock-wrap--mini' : ''}`}>
        <Dock
          items={dockItems}
          panelHeight={48}
          baseItemSize={70}
          magnification={108}
        />
      </div>}
      <div className="vesper-power">
        {powerError && <p role="alert">{powerError}</p>}
        <button type="button" onClick={() => powerOff()} disabled={Boolean(powerState) && powerState !== 'sleeping'}>
          {powerState === 'offline' ? 'Vesper offline' : powerState === 'stopping' ? 'Stopping…' : 'Shut down Vesper'}
        </button>
      </div>
      {webSources && <aside className="web-sources">
        <button type="button" aria-label="Dismiss search sources" onClick={() => setWebSources(null)}>×</button>
        <details>
          <summary>Search sources · {webSources.sources.length}</summary>
          <p>{webSources.query}</p>
          <ul>{webSources.sources.map(source => <li key={source.url}>
            <a href={source.url} target="_blank" rel="noreferrer">{source.title}</a>
          </li>)}</ul>
        </details>
      </aside>}
      {workNotices.length > 0 && <aside className="work-notice-stack" aria-live="polite">
        {workNotices.map(notice => <div className="work-notice" key={notice.id}>
          <strong>{notice.title}</strong><p>{notice.body}</p>
        </div>)}
      </aside>}
    </div>
  );
}

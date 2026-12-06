import { useState, useRef, useEffect, useCallback, useMemo } from 'react';
import FloatingLines from './FloatingLines.jsx';
import Folder from './Folder.jsx';
import { useVesper } from '../VesperContext.jsx';
import './ChatPage.css';

let uid = 0;
const nextId = () => ++uid;

// stable so FloatingLines never re-inits its WebGL context on re-render
const FLOAT_GRADIENT = ['#5227ff', '#e100ff', '#2f4ba2'];

const makeSession = (title, msgs) => ({
  id: nextId(),
  title,
  messages: msgs.map((m) => ({ id: nextId(), ...m, files: m.files || [] }))
});

const INITIAL_SESSIONS = [
  makeSession('New chat', [{ role: 'bot', text: 'Hey, I’m Vesper. How can I help today?' }]),
  makeSession('Project ideas', [
    { role: 'me', text: 'Give me a few app ideas.' },
    { role: 'bot', text: 'Sure — a habit tracker, a mood journal, and a focus timer.' }
  ]),
  makeSession('Design notes', [
    { role: 'me', text: 'What palette should I use?' },
    { role: 'bot', text: 'Deep violet with electric purple accents fits the vibe.' }
  ]),
  makeSession('Travel plan', [
    { role: 'me', text: 'Plan a 3-day trip.' },
    { role: 'bot', text: 'Day 1 explore, day 2 nature, day 3 food & rest.' }
  ]),
  makeSession('Code review', [{ role: 'bot', text: 'Paste the snippet and I’ll take a look.' }]),
  makeSession('Marketing copy', [{ role: 'bot', text: 'Tell me about the product first.' }]),
  makeSession('Random thoughts', [{ role: 'bot', text: 'A blank canvas — start whenever.' }])
];

// split a list into groups of `size`
const chunk = (arr, size) => {
  const out = [];
  for (let i = 0; i < arr.length; i += size) out.push(arr.slice(i, i + size));
  return out;
};

export default function ChatPage() {
  const [sessions, setSessions] = useState(INITIAL_SESSIONS);
  const [activeId, setActiveId] = useState(INITIAL_SESSIONS[0].id);
  const [text, setText] = useState('');
  const [attachments, setAttachments] = useState([]); // { id, name, type, url, isImage }
  const [menuOpen, setMenuOpen] = useState(false);

  // history folder popover
  const [histOpen, setHistOpen] = useState(false);
  const [histPage, setHistPage] = useState(0);
  const [slideDir, setSlideDir] = useState('right'); // 'left' | 'right'

  const scrollRef = useRef(null);
  const fileInputRef = useRef(null);
  const photoInputRef = useRef(null);
  const wheelLock = useRef(false);

  // Real bridge to the Python vesper (typed-command channel).
  const { send: vesperSend, request: vesperRequest, connected } = useVesper();

  const active = sessions.find((s) => s.id === activeId) ?? sessions[0];
  const pages = chunk(sessions, 3); // history shown three per page
  const pageCount = Math.max(pages.length, 1);
  const curPage = Math.min(histPage, pageCount - 1);

  // memoized once — keeps the WebGL background from rebuilding on every keystroke
  const background = useMemo(
    () => (
      <FloatingLines linesGradient={FLOAT_GRADIENT} animationSpeed={1} interactive={true} parallax={true} />
    ),
    []
  );

  // keep the conversation scrolled to the newest message
  useEffect(() => {
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [active.messages, activeId]);

  // page the history left/right with a slide
  const goPage = useCallback(
    (dir) => {
      setHistPage((p) => {
        const next = Math.min(Math.max(p + dir, 0), pageCount - 1);
        if (next !== p) setSlideDir(dir > 0 ? 'right' : 'left');
        return next;
      });
    },
    [pageCount]
  );

  // two-finger touchpad: vertical OR horizontal swipe pages the history, one step per gesture
  const onPopWheel = useCallback(
    (e) => {
      const d = Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY;
      if (Math.abs(d) < 6 || wheelLock.current) return;
      wheelLock.current = true;
      goPage(d > 0 ? 1 : -1);
      setTimeout(() => {
        wheelLock.current = false;
      }, 320);
    },
    [goPage]
  );

  const addFiles = useCallback((fileList) => {
    const incoming = Array.from(fileList).map((f) => ({
      id: nextId(),
      name: f.name,
      type: f.type,
      url: URL.createObjectURL(f),
      isImage: f.type.startsWith('image/'),
      file: f
    }));
    setAttachments((prev) => [...prev, ...incoming]);
  }, []);

  const removeAttachment = (id) => setAttachments((prev) => prev.filter((a) => a.id !== id));

  const newChat = () => {
    const s = makeSession('New chat', [{ role: 'bot', text: 'Fresh chat — what’s up?' }]);
    setSessions((prev) => [s, ...prev]);
    setActiveId(s.id);
    setText('');
    setAttachments([]);
    setMenuOpen(false);
    setHistPage(0);
    setSlideDir('left');
  };

  const pickChat = (id) => {
    setActiveId(id);
    setHistOpen(false);
  };

  const send = async () => {
    const trimmed = text.trim();
    if (!trimmed && attachments.length === 0) return;

    const mine = { id: nextId(), role: 'me', text: trimmed, files: attachments };
    const typingId = nextId();
    const targetId = activeId;

    // Append the user's message + a transient "typing…" bubble.
    setSessions((prev) =>
      prev.map((s) => {
        if (s.id !== targetId) return s;
        const isFirstUserMsg = !s.messages.some((m) => m.role === 'me');
        const title =
          isFirstUserMsg && trimmed ? trimmed.slice(0, 22) + (trimmed.length > 22 ? '…' : '') : s.title;
        return {
          ...s, title,
          messages: [...s.messages, mine,
            { id: typingId, role: 'bot', text: '', typing: true, files: [] }],
        };
      })
    );

    setText('');
    setAttachments([]);
    setMenuOpen(false);

    // Route text and actual attachment bytes to the real backend.
    let replyText = '';
    let ok = true;
    if (attachments.length) {
      try {
        const encoded = await Promise.all(attachments.map((attachment) => new Promise((resolve, reject) => {
          const reader = new FileReader();
          reader.onload = () => resolve({ name: attachment.name, type: attachment.type, data: reader.result });
          reader.onerror = () => reject(reader.error);
          reader.readAsDataURL(attachment.file);
        })));
        const reply = await vesperRequest('chat_attachments', { message: trimmed, attachments: encoded });
        replyText = reply.text || 'Files received.';
      } catch (e) {
        ok = false;
        replyText = e?.message || 'Could not upload that file.';
      }
    } else if (!trimmed) {
      ok = false;
      replyText = "I can't open attachments yet, Sir — tell me in text and I'm on it.";
    } else {
      try {
        replyText = (await vesperSend(trimmed)) || '…';
      } catch (e) {
        ok = false;
        replyText =
          e?.message === 'timeout'
            ? 'That took too long, Sir — try again in a moment.'
            : "I'm offline right now, Sir. Start vesper.py and I'll be right here.";
      }
    }

    // Replace the "typing…" placeholder with the actual reply.
    setSessions((prev) =>
      prev.map((s) =>
        s.id === targetId
          ? {
              ...s,
              messages: s.messages.map((m) =>
                m.id === typingId ? { ...m, text: replyText, typing: false, error: !ok } : m
              ),
            }
          : s
      )
    );
  };

  const onKeyDown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      send();
    }
  };

  const previewOf = (s) => {
    const last = s.messages[s.messages.length - 1];
    return last ? last.text || (last.files?.length ? '📎 attachment' : '') : '';
  };

  return (
    <div className="chat">
      {/* FloatingLines background (memoized — mounts once) */}
      <div className="chat-bg">{background}</div>

      <div className="chat-shell">
        {/* ---------- History bar: ONE folder icon → click opens 3 white pages ---------- */}
        <div className="history-bar">
          <div className="history-folder">
            <button
              className={`folder-ico ${histOpen ? 'folder-ico--open' : ''}`}
              onClick={() => setHistOpen((o) => !o)}
              aria-label="Chat history"
              aria-expanded={histOpen}
            >
              <Folder color="#5227FF" size={0.6} />
            </button>

            {histOpen && (
              <div className="hist-pop" onWheel={onPopWheel}>
                <button
                  className="hist-nav"
                  onClick={() => goPage(-1)}
                  disabled={curPage === 0}
                  aria-label="Previous"
                >
                  ‹
                </button>

                <div className="hist-window">
                  {/* re-keyed on page so the slide animation replays each change */}
                  <div className="hist-stack" key={curPage} data-dir={slideDir}>
                    {(pages[curPage] || []).map((s, i) => (
                      <button
                        key={s.id}
                        className={`page-card ${s.id === activeId ? 'page-card--active' : ''}`}
                        style={{ '--i': i }}
                        onClick={() => pickChat(s.id)}
                      >
                        <span className="page-card-title">{s.title}</span>
                        <span className="page-card-sub">{previewOf(s)}</span>
                      </button>
                    ))}
                  </div>
                </div>

                <button
                  className="hist-nav"
                  onClick={() => goPage(1)}
                  disabled={curPage >= pageCount - 1}
                  aria-label="Next"
                >
                  ›
                </button>

                <div className="hist-dots">
                  {pages.map((_, i) => (
                    <span key={i} className={`hist-dot ${i === curPage ? 'on' : ''}`} />
                  ))}
                </div>
              </div>
            )}
          </div>

          <span className="history-label">{histOpen ? 'Pick a chat' : 'History'}</span>

          <button className="new-chat" onClick={newChat} aria-label="New chat">+</button>
        </div>

        {/* ---------- Conversation ---------- */}
        <header className="chat-head">
          <span
            className={`chat-dot ${connected ? 'chat-dot--on' : 'chat-dot--off'}`}
            title={connected ? 'Connected to vesper' : 'vesper offline'}
          />
          <h2 className="chat-title">{active.title}</h2>
        </header>

        <div className="chat-scroll" ref={scrollRef}>
          {active.messages.map((m) => (
            <div key={m.id} className={`msg ${m.role === 'me' ? 'msg--me' : 'msg--bot'}`}>
              <div className={`bubble ${m.error ? 'bubble--error' : ''}`}>
                {m.files && m.files.length > 0 && (
                  <div className="bubble-files">
                    {m.files.map((f) =>
                      f.isImage ? (
                        <img key={f.id} className="bubble-img" src={f.url} alt={f.name} />
                      ) : (
                        <div key={f.id} className="bubble-file">
                          <FileIcon />
                          <span className="bubble-file-name">{f.name}</span>
                        </div>
                      )
                    )}
                  </div>
                )}
                {m.typing ? (
                  <span className="typing-dots" aria-label="Vesper is thinking">
                    <i /><i /><i />
                  </span>
                ) : (
                  m.text && <p className="bubble-text">{m.text}</p>
                )}
              </div>
            </div>
          ))}
        </div>

        {attachments.length > 0 && (
          <div className="attach-row">
            {attachments.map((a) => (
              <div key={a.id} className="attach-chip">
                {a.isImage ? (
                  <img className="attach-thumb" src={a.url} alt={a.name} />
                ) : (
                  <span className="attach-fileicon"><FileIcon /></span>
                )}
                <span className="attach-name">{a.name}</span>
                <button className="attach-x" onClick={() => removeAttachment(a.id)} aria-label="Remove">×</button>
              </div>
            ))}
          </div>
        )}

        <div className="composer">
          <div className="plus-wrap">
            <button
              className={`plus-btn ${menuOpen ? 'plus-btn--open' : ''}`}
              onClick={() => setMenuOpen((v) => !v)}
              aria-label="Add attachment"
            >
              <PlusIcon />
            </button>
            {menuOpen && (
              <div className="plus-menu">
                <button
                  className="plus-item"
                  onClick={() => {
                    photoInputRef.current?.click();
                    setMenuOpen(false);
                  }}
                >
                  <PhotoIcon /> Photo
                </button>
                <button
                  className="plus-item"
                  onClick={() => {
                    fileInputRef.current?.click();
                    setMenuOpen(false);
                  }}
                >
                  <FileIcon /> File
                </button>
              </div>
            )}
          </div>

          <input
            className="composer-input"
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={onKeyDown}
            placeholder="Message Vesper…"
          />

          <button className="send-btn" onClick={send} aria-label="Send">
            <SendIcon />
          </button>
        </div>

        {/* hidden inputs */}
        <input
          ref={photoInputRef}
          type="file"
          accept="image/*"
          multiple
          hidden
          onChange={(e) => {
            if (e.target.files?.length) addFiles(e.target.files);
            e.target.value = '';
          }}
        />
        <input
          ref={fileInputRef}
          type="file"
          multiple
          hidden
          onChange={(e) => {
            if (e.target.files?.length) addFiles(e.target.files);
            e.target.value = '';
          }}
        />
      </div>
    </div>
  );
}

/* ---- inline icons ---- */
function PlusIcon() {
  return (
    <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
      <path d="M12 5v14M5 12h14" />
    </svg>
  );
}
function SendIcon() {
  return (
    <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="m22 2-7 20-4-9-9-4Z" /><path d="M22 2 11 13" />
    </svg>
  );
}
function PhotoIcon() {
  return (
    <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <rect x="3" y="3" width="18" height="18" rx="2" /><circle cx="9" cy="9" r="2" /><path d="m21 15-5-5L5 21" />
    </svg>
  );
}
function FileIcon() {
  return (
    <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8Z" /><path d="M14 2v6h6" />
    </svg>
  );
}

import { useCallback, useEffect, useMemo, useState } from 'react';
import { useVesper } from '../VesperContext.jsx';
import './GameLibrary.css';

const sourceLabel = {
  disk: 'LOCAL',
  steam: 'STEAM',
  epic: 'EPIC',
};

function compactPath(value = '') {
  if (value.length <= 62) return value;
  return `${value.slice(0, 24)}…${value.slice(-35)}`;
}

function installedDate(value) {
  if (!value) return 'Installed locally';
  return new Date(value * 1000).toLocaleDateString(undefined, {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
  });
}

export default function GameLibrary() {
  const { connected, request } = useVesper();
  const [games, setGames] = useState([]);
  const [query, setQuery] = useState('');
  const [loading, setLoading] = useState(false);
  const [launching, setLaunching] = useState('');
  const [status, setStatus] = useState('Waiting for VESPER bridge…');
  const [refreshedAt, setRefreshedAt] = useState(null);

  const refresh = useCallback(async () => {
    if (!connected || loading) return;
    setLoading(true);
    setStatus('Scanning verified game folders and launcher manifests…');
    try {
      const reply = await request('game_library', { refresh: true });
      setGames(reply.games || []);
      setRefreshedAt(reply.refreshed_at ? new Date(reply.refreshed_at * 1000) : new Date());
      setStatus(`${reply.count || 0} verified games ready`);
    } catch (error) {
      setStatus(`Game scan failed: ${error.message}`);
    } finally {
      setLoading(false);
    }
  }, [connected, loading, request]);

  useEffect(() => {
    if (connected) refresh();
    else setStatus('Bridge offline — start VESPER to scan games');
    // Refresh on every Game Library opening. `refresh` changes while loading,
    // so intentionally key this mount/connect effect only to connectivity.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [connected]);

  const visibleGames = useMemo(() => {
    const needle = query.trim().toLowerCase();
    if (!needle) return games;
    return games.filter((game) => (
      `${game.name} ${game.executable} ${game.install_dir} ${game.source}`
        .toLowerCase()
        .includes(needle)
    ));
  }, [games, query]);

  const launch = async (game) => {
    if (!connected || launching) return;
    setLaunching(game.name);
    setStatus(`Launching ${game.name}…`);
    try {
      const reply = await request('game_launch', { name: game.name });
      setStatus(reply.message || `${game.name} launched`);
    } catch (error) {
      setStatus(`Launch failed: ${error.message}`);
    } finally {
      setLaunching('');
    }
  };

  return (
    <section className="game-library">
      <div className="game-library-glow game-library-glow--one" />
      <div className="game-library-glow game-library-glow--two" />
      <header className="game-library-head">
        <div>
          <span className="game-library-kicker">LOCAL GAME INTELLIGENCE</span>
          <h2>Game Library</h2>
          <p>{status}</p>
        </div>
        <div className="game-library-actions">
          <label>
            <span>⌕</span>
            <input
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="Search installed games"
            />
          </label>
          <button disabled={!connected || loading} onClick={refresh}>
            {loading ? 'Scanning…' : 'Refresh library'}
          </button>
        </div>
      </header>

      <div className="game-library-meta">
        <span><b>{games.length}</b> verified installs</span>
        <span>{refreshedAt ? `Refreshed ${refreshedAt.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}` : 'Auto-refreshes whenever opened'}</span>
      </div>

      <main className="game-grid">
        {visibleGames.map((game, index) => (
          <article
            className="game-card"
            key={`${game.source}-${game.launch}`}
            style={{ '--game-index': index }}
          >
            <div className="game-card-art">
              <span>{sourceLabel[game.source] || game.source?.toUpperCase() || 'PC'}</span>
              <strong>{game.name.slice(0, 1).toUpperCase()}</strong>
              <i>{game.verified ? 'VERIFIED' : 'UNAVAILABLE'}</i>
            </div>
            <div className="game-card-copy">
              <small>{installedDate(game.modified)}</small>
              <h3>{game.name}</h3>
              <p title={game.install_dir}>{compactPath(game.install_dir)}</p>
              <footer>
                <code>{game.executable || 'Launcher protocol'}</code>
                <button
                  disabled={!game.verified || !!launching}
                  onClick={() => launch(game)}
                >
                  {launching === game.name ? 'Starting…' : 'Play'}
                </button>
              </footer>
            </div>
          </article>
        ))}
      </main>

      {!loading && !visibleGames.length && (
        <div className="game-library-empty">
          <b>{games.length ? 'No matching game' : 'No verified game found'}</b>
          <p>{games.length ? 'Try another title or executable name.' : 'Install or extract a game, then refresh this library.'}</p>
        </div>
      )}
    </section>
  );
}

import { useEffect, useMemo, useState } from 'react';
import Orb from './Orb.jsx';
import './ProductComparePanel.css';

const money = (value) => {
  const amount = Number(value);
  return Number.isFinite(amount) ? `₹${amount.toLocaleString('en-IN')}` : 'Price unavailable';
};

const profileChips = (profile = {}) => {
  const chips = [];
  if (profile.budget_max) chips.push(`Under ${money(profile.budget_max)}`);
  (profile.colors || []).slice(-2).forEach((value) => chips.push(value));
  (profile.materials || []).slice(-2).forEach((value) => chips.push(value));
  (profile.styles || []).slice(-2).forEach((value) => chips.push(value));
  return chips;
};

function ProductArt({ product, index }) {
  const [failed, setFailed] = useState(false);
  if (product.image && !failed) {
    return (
      <img
        src={product.image}
        alt=""
        loading="lazy"
        referrerPolicy="no-referrer"
        onError={() => setFailed(true)}
      />
    );
  }
  return (
    <div className={`shop-art shop-art--${index % 6}`} aria-hidden="true">
      <span />
      <i />
    </div>
  );
}

export default function ProductComparePanel({
  comparison,
  onClose,
  onRefine,
  voiceState = 'idle',
  amplitude = 0,
  onVoice,
}) {
  const [refining, setRefining] = useState(false);
  const products = useMemo(
    () => (Array.isArray(comparison?.products) ? comparison.products.slice(0, 24) : []),
    [comparison],
  );
  const chips = useMemo(
    () => profileChips(comparison?.personalization),
    [comparison],
  );

  useEffect(() => setRefining(false), [comparison?.generation, comparison?.generated_at]);
  if (!comparison) return null;

  const valuePick = comparison.value_pick || products[0] || comparison.cheapest;
  const runRefine = async (message) => {
    if (!onRefine || refining) return;
    setRefining(true);
    try {
      await onRefine(message);
    } finally {
      window.setTimeout(() => setRefining(false), 900);
    }
  };

  return (
    <aside
      className={`shop-discovery ${refining ? 'shop-discovery--refining' : ''}`}
      aria-live="polite"
      aria-label="Personalized shopping recommendations"
    >
      <div className="shop-ambient shop-ambient--one" />
      <div className="shop-ambient shop-ambient--two" />

      <section className="shop-guide">
        <div className="shop-brand">
          <span className="shop-brand__mark">V</span>
          <span>VESPER / SHOP</span>
        </div>

        <button
          className={`shop-orb ${voiceState === 'listening' ? 'shop-orb--listening' : ''}`}
          type="button"
          onClick={onVoice}
          aria-label={voiceState === 'idle' ? 'Start voice' : 'Stop voice'}
          style={{
            '--shop-orb-scale': voiceState === 'speaking'
              ? 1 + Math.min(Number(amplitude) || 0, 1) * 0.1
              : 1,
          }}
        >
          <Orb
            hue={265}
            hoverIntensity={voiceState === 'thinking' ? 0.62 : 0.35}
            rotateOnHover
            forceHoverState={voiceState === 'thinking'}
            backgroundColor="#05030a"
          />
        </button>

        <div className="shop-guide__copy">
          <span className="shop-kicker">TASTE ENGINE · GEN {comparison.generation || 1}</span>
          <h2>I’m learning what feels right.</h2>
          <p>Every “not this” removes repeats and retunes price, material, colour and style.</p>
        </div>

        <div className="shop-profile">
          <span>Your live taste</span>
          <div>
            {chips.length
              ? chips.map((chip) => <b key={chip}>{chip}</b>)
              : <b>Low price · premium feel</b>}
          </div>
        </div>

        <div className="shop-refine">
          <span>Shape the next shortlist</span>
          <button type="button" onClick={() => runRefine('nahi, koi aur achhe choices dikhao')}>
            Aur achhe
          </button>
          <button type="button" onClick={() => runRefine('aur saste options dikhao')}>
            Lower price
          </button>
          <button type="button" onClick={() => runRefine('more premium material dikhao')}>
            Premium feel
          </button>
          <button type="button" onClick={() => runRefine('different colors aur fresh designs dikhao')}>
            New colours
          </button>
        </div>

        <p className="shop-guide__note">VESPER compares visible listings. It never orders without you.</p>
      </section>

      <main className="shop-results" key={`${comparison.generation}-${comparison.generated_at}`}>
        <header className="shop-results__head">
          <div>
            <span className="shop-kicker">CURATED FOR YOU</span>
            <h1>{comparison.query || 'Your shortlist'}</h1>
            <p>{products.length} choices, re-ranked around value and quality.</p>
          </div>
          <div className="shop-results__actions">
            <span><i /> LIVE PRICES</span>
            <button type="button" onClick={onClose} aria-label="Close shopping mode">×</button>
          </div>
        </header>

        {valuePick && (
          <section className="shop-hero">
            <div className="shop-hero__art">
              <ProductArt product={valuePick} index={0} />
              <span>01 / VESPER PICK</span>
            </div>
            <div className="shop-hero__copy">
              <span className="shop-kicker">BEST VALUE MATCH</span>
              <h3>{valuePick.name}</h3>
              <p>
                {(comparison.recommendation || 'Strong price-to-quality balance for your current taste.')
                  .replace(/^\[[^\]]+\]\s*/, '')}
              </p>
              <div className="shop-hero__meta">
                <strong>{money(valuePick.price)}</strong>
                <span>{valuePick.rating ? `${valuePick.rating} ★` : 'New find'}</span>
                <span>{valuePick.platform}</span>
              </div>
              <div className="shop-score">
                <span><i style={{ width: `${valuePick.match_score || 82}%` }} /></span>
                <b>{valuePick.match_score || 82}% taste match</b>
              </div>
            </div>
          </section>
        )}

        <div className="shop-section-title">
          <span>TOP CHOICES</span>
          <p>Lowest-price premium picks rise first</p>
        </div>

        <section className="shop-grid">
          {products.map((product, index) => {
            const body = (
              <>
                <div className="shop-card__art">
                  <ProductArt product={product} index={index} />
                  <span>{String(index + 1).padStart(2, '0')}</span>
                  {index < 3 && <b>{index === 0 ? 'BEST MATCH' : 'TOP VALUE'}</b>}
                </div>
                <div className="shop-card__body">
                  <div className="shop-card__top">
                    <span>{product.platform}</span>
                    <span>{product.rating ? `${product.rating} ★` : 'New'}</span>
                  </div>
                  <h3>{product.name}</h3>
                  <p>{product.match_reason || [product.material, product.color].filter(Boolean).join(' · ') || 'Low-price value'}</p>
                  <div className="shop-card__price">
                    <strong>{money(product.price)}</strong>
                    <span>{product.match_score || 75}% match</span>
                  </div>
                </div>
              </>
            );
            return product.url ? (
              <a
                className="shop-card"
                key={product.id || `${product.platform}-${product.name}-${index}`}
                href={product.url}
                target="_blank"
                rel="noreferrer"
                aria-label={`Open ${product.name} on ${product.platform}`}
              >
                {body}
              </a>
            ) : (
              <article
                className="shop-card"
                key={product.id || `${product.platform}-${product.name}-${index}`}
              >
                {body}
              </article>
            );
          })}
        </section>
      </main>

      {refining && (
        <div className="shop-retune" role="status">
          <span><i /><i /><i /></span>
          <b>Retuning your taste map</b>
          <p>Dropping repeats. Finding better value.</p>
        </div>
      )}
    </aside>
  );
}

(function () {
  const home = document.getElementById('home');
  const presence = document.getElementById('presence');
  const canvas = document.getElementById('auraCanvas');
  const ctx = canvas.getContext('2d');
  const sheet = document.getElementById('workSheet');
  const status = document.getElementById('liveStatus');
  const wakeCopy = document.getElementById('wakeCopy');
  let speaking = false, connected = false, energy = 0, targetEnergy = 0, startedAt = performance.now();

  function bridge(method, arg) {
    if (window.VesperAndroid && typeof window.VesperAndroid[method] === 'function') window.VesperAndroid[method](arg);
  }
  function setSheet(open) {
    home.classList.toggle('work-open', open);
    sheet.setAttribute('aria-hidden', String(!open));
    const work = document.querySelector('[data-id="work"]');
    const homeItem = document.querySelector('[data-id="home"]');
    if (work && homeItem) { work.classList.toggle('active', open); homeItem.classList.toggle('active', !open); }
  }
  window.createVesperDock(document.getElementById('dock'), (id) => {
    if (id === 'work') setSheet(true);
    else if (id === 'voice') { setSheet(false); bridge('wake'); }
    else setSheet(false);
  });
  document.getElementById('closeWork').addEventListener('click', () => setSheet(false));
  document.querySelectorAll('[data-route]').forEach((button) => button.addEventListener('click', () => bridge('navigate', button.dataset.route)));
  presence.addEventListener('click', () => { bridge('wake'); presence.classList.add('tapped'); setTimeout(() => presence.classList.remove('tapped'), 500); });

  function resize() {
    const dpr = Math.min(devicePixelRatio || 1, 2), r = presence.getBoundingClientRect();
    canvas.width = r.width * dpr; canvas.height = r.height * dpr;
    canvas.style.width = r.width + 'px'; canvas.style.height = r.height + 'px';
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }
  new ResizeObserver(resize).observe(presence); resize();

  function draw(now) {
    const w = canvas.clientWidth, h = canvas.clientHeight, cx = w / 2, cy = h / 2;
    targetEnergy = speaking ? 1 : connected ? .18 : 0;
    energy += (targetEnergy - energy) * (speaking ? .055 : .028);
    home.style.setProperty('--energy', energy.toFixed(3));
    ctx.clearRect(0, 0, w, h);
    const t = (now - startedAt) / 1000, base = Math.min(w, h) * (.16 + energy * .025);
    ctx.save(); ctx.translate(cx, cy); ctx.globalCompositeOperation = 'screen';
    for (let s = 0; s < 6; s++) {
      const angle = t * (.18 + s * .018) + s * Math.PI / 3;
      const length = base * (2.9 + Math.sin(t * .7 + s) * .35 + energy * .8);
      const grad = ctx.createLinearGradient(-length, 0, length, 0);
      grad.addColorStop(0, 'rgba(194,87,255,0)'); grad.addColorStop(.37, `rgba(160,74,255,${.08 + energy * .2})`);
      grad.addColorStop(.5, `rgba(255,255,255,${.15 + energy * .25})`); grad.addColorStop(.63, `rgba(75,211,255,${.08 + energy * .16})`); grad.addColorStop(1, 'rgba(75,211,255,0)');
      ctx.save(); ctx.rotate(angle); ctx.strokeStyle = grad; ctx.lineWidth = 1.2 + energy * 2.4; ctx.beginPath();
      ctx.moveTo(-length, Math.sin(t * 1.5 + s) * 8); ctx.bezierCurveTo(-base, -20 - s * 2, base, 20 + s * 2, length, -Math.sin(t + s) * 8); ctx.stroke(); ctx.restore();
    }
    for (let i = 0; i < 5; i++) {
      const r = base * (1.05 + i * .2 + Math.sin(t * .55 + i) * .018) * (1 + energy * .12);
      const start = t * (.16 + i * .025) + i;
      ctx.strokeStyle = i % 2 ? `rgba(91,209,255,${.14 + energy * .22})` : `rgba(176,91,255,${.13 + energy * .2})`;
      ctx.lineWidth = .7 + (4 - i) * .22; ctx.beginPath(); ctx.arc(0, 0, r, start, start + Math.PI * (1.18 + i * .08)); ctx.stroke();
    }
    ctx.restore(); requestAnimationFrame(draw);
  }
  requestAnimationFrame(draw);

  window.VesperUI = { setLiveState(isSpeaking, isConnected) {
    speaking = !!isSpeaking; connected = !!isConnected;
    home.classList.toggle('speaking', speaking); home.classList.toggle('connected', connected);
    status.querySelector('b').textContent = speaking ? 'SPEAKING' : connected ? 'LISTENING' : 'STANDBY';
    wakeCopy.textContent = speaking ? 'VESPER IS SPEAKING' : connected ? 'LISTENING' : 'TAP TO WAKE';
  }};
})();

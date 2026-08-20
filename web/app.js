/* Laeb SPA — vanilla JS, no build step.
   Served by nginx, which proxies /api/* to the gateway so the browser stays
   same-origin and no service needs CORS configuration. */

const API = '/api/v1';
const S = {
  token: localStorage.getItem('laeb.token') || null,
  user: JSON.parse(localStorage.getItem('laeb.user') || 'null'),
  heartbeat: null,
};

/* ---------- helpers ---------- */
const $ = (sel, root = document) => root.querySelector(sel);
const el = (html) => { const t = document.createElement('template'); t.innerHTML = html.trim(); return t.content.firstElementChild; };
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const money = (m) => (m == null ? '—' : (m / 100).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 }));
const when = (iso) => { if (!iso) return ''; const d = new Date(iso); const s = (Date.now() - d) / 1000;
  if (s < 60) return 'just now'; if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`; return d.toLocaleDateString(); };
const uuid = () => (crypto.randomUUID ? crypto.randomUUID() : String(Date.now()) + Math.random());
const initials = (n) => (n || '?').slice(0, 2).toUpperCase();
const has = (...roles) => !!S.user && (S.user.roles || []).some(r => r === 'ADMIN' || roles.includes(r));

function toggleTheme() {
  const cur = document.documentElement.getAttribute('data-theme');
  const next = cur === 'dark' ? 'light' : cur === 'light' ? '' : 'dark';
  if (next) document.documentElement.setAttribute('data-theme', next);
  else document.documentElement.removeAttribute('data-theme');
  localStorage.setItem('laeb.theme', next);
}

function toast(msg, kind = 'ok') {
  const t = el(`<div class="toast ${kind}"><span>${kind === 'ok' ? '✓' : '⚠'}</span><span>${esc(msg)}</span></div>`);
  $('#toasts').appendChild(t);
  setTimeout(() => { t.style.opacity = '0'; setTimeout(() => t.remove(), 200); }, 3600);
}

/* Friendly text for the platform's coded errors, so users never see a raw code. */
const ERRORS = {
  NOT_GAME_OWNER: 'Only people who own this game can review it.',
  NOT_CONTENT_OWNER: 'You can only edit your own content.',
  ALREADY_OWNED: 'This game is already in your library.',
  INSUFFICIENT_FUNDS: 'Not enough balance — top up your wallet first.',
  REFUND_WINDOW_EXPIRED: 'The 12-hour refund window has passed.',
  REVIEW_ALREADY_EXISTS: 'You have already reviewed this game.',
  GIFTCARD_ALREADY_REDEEMED: 'That gift card has already been used.',
  GIFTCARD_NOT_FOUND: 'No gift card with that code.',
  CANNOT_GIFT_TO_SELF: 'You cannot gift a game to yourself.',
  GAME_NOT_PUBLISHED: 'This game is not on sale yet.',
  ILLEGAL_TRANSITION: 'That step is not allowed from the current state.',
  INSUFFICIENT_ITEMS: 'You do not have enough of this item to sell.',
  UNAUTHENTICATED: 'Please sign in again.',
  TOKEN_EXPIRED: 'Your session expired — please sign in again.',
  FORBIDDEN: 'You do not have permission to do that.',
};

async function api(path, { method = 'GET', body, auth = true, idem = false } = {}) {
  const headers = { 'content-type': 'application/json' };
  if (auth && S.token) headers.Authorization = `Bearer ${S.token}`;
  if (idem) headers['Idempotency-Key'] = uuid();
  const res = await fetch(API + path, { method, headers, body: body ? JSON.stringify(body) : undefined });
  if (res.status === 204) return null;
  const text = await res.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = text; }
  if (!res.ok) {
    const code = data?.error?.code || data?.detail || `HTTP_${res.status}`;
    if (res.status === 401 && S.token) { signOut(true); }
    const e = new Error(ERRORS[code] || data?.error?.message || String(code));
    e.code = code; e.status = res.status;
    throw e;
  }
  return data;
}

/* ---------- session ---------- */
function saveSession(token, user) {
  S.token = token; S.user = user;
  localStorage.setItem('laeb.token', token);
  localStorage.setItem('laeb.user', JSON.stringify(user));
  startHeartbeat();
}
function signOut(silent) {
  S.token = null; S.user = null;
  localStorage.removeItem('laeb.token'); localStorage.removeItem('laeb.user');
  if (S.heartbeat) clearInterval(S.heartbeat);
  if (!silent) toast('Signed out');
  document.body.classList.remove('locked');
  location.hash = '#/';
  render();
}
function startHeartbeat() {
  if (S.heartbeat) clearInterval(S.heartbeat);
  const beat = () => api('/profile/presence/heartbeat', { method: 'POST' }).catch(() => {});
  beat();
  S.heartbeat = setInterval(beat, 30000);   // US-08: 60s TTL, refreshed twice per window
}

/* ---------- chrome ---------- */
const NAV = [
  { href: '#/store', label: 'Store' },
  { href: '#/library', label: 'Library' },
  { href: '#/market', label: 'Market' },
  { href: '#/festivals', label: 'Festivals' },
  { href: '#/wallet', label: 'Wallet' },
  { href: '#/achievements', label: 'Badges' },
  { href: '#/developer', label: 'Developer', roles: ['DEVELOPER'] },
  { href: '#/support', label: 'Support', roles: ['SUPPORT'] },
  { href: '#/admin', label: 'Admin', roles: ['ADMIN'] },
];

function renderChrome() {
  const bar = $('#topbar');
  if (!S.user) { bar.hidden = true; return; }
  const here = location.hash.split('/')[1] || 'store';
  $('#nav').innerHTML = NAV
    .filter(n => !n.roles || has(...n.roles))
    .map(n => `<a href="${n.href}" class="${n.href.includes(here) ? 'active' : ''}">${n.label}</a>`).join('');
  $('#user-chip').innerHTML =
    `<a href="#/profile/${S.user.userId}" class="row" style="gap:8px">
       <span class="avatar">${initials(S.user.username)}</span>
     </a>
     <button class="btn ghost sm" id="signout">Sign out</button>`;
  $('#signout').onclick = () => signOut();
  refreshNotifCount();
}

async function refreshNotifCount() {
  if (!S.user) return;
  try {
    const d = await api('/notification/notifications/me?unreadOnly=true&limit=1');
    const b = $('#notif-count');
    b.hidden = !d.unread; b.textContent = d.unread > 99 ? '99+' : d.unread;
  } catch {}
}

/* ---------- modal ---------- */
function modal({ title, body, confirm = 'Confirm', onConfirm, danger }) {
  const back = el(`<div class="modal-backdrop"><div class="modal" role="dialog" aria-modal="true">
      <header><h2 style="margin:0">${esc(title)}</h2>
      <button class="icon-btn" data-x aria-label="Close">✕</button></header>
      <div class="body">${body}</div>
      <footer><button class="btn" data-x>Cancel</button>
      <button class="btn ${danger ? 'danger' : 'primary'}" data-go>${esc(confirm)}</button></footer>
    </div></div>`);
  const close = () => back.remove();
  back.querySelectorAll('[data-x]').forEach(b => b.onclick = close);
  back.onclick = (e) => { if (e.target === back) close(); };
  document.addEventListener('keydown', function onEsc(e) {
    if (e.key === 'Escape') { close(); document.removeEventListener('keydown', onEsc); }
  });
  back.querySelector('[data-go]').onclick = async (e) => {
    const btn = e.currentTarget; btn.disabled = true;
    try { await onConfirm(back); close(); }
    catch (err) { toast(err.message, 'err'); btn.disabled = false; }
  };
  $('#modal-root').appendChild(back);
  const first = back.querySelector('input, textarea, select');
  if (first) first.focus();
  return back;
}

/* ---------- views ---------- */
const V = {};

V.landing = async () => {
  const v = el(`<div class="landing">
    <div class="landing-nav">
      <a class="brand" href="#/">
        <img class="brand-logo" src="/laeb-mark.png" alt="Laeb" />
        <span class="brand-word">Laeb</span>
      </a>
      <span class="spacer"></span>
      <button class="icon-btn" id="lt" title="Toggle theme" aria-label="Toggle theme">◐</button>
      <a class="btn" href="#/login">Sign in</a>
      <a class="btn primary" href="#/signup">Create account</a>
    </div>

    <section class="hero">
      <div>
        <div class="gold-rule"></div>
        <h1>Where games find<br/>their <span class="accent">players</span>.</h1>
        <p class="lede">A marketplace for independent studios and the people who love
          what they make. Publish, buy, gift, trade in-game items, and argue about
          builds in the forums.</p>
        <div class="hero-actions">
          <a class="btn primary" href="#/signup">Create your account</a>
          <a class="btn" href="#/login">I already have one</a>
        </div>
        <div class="hero-stats" id="stats">
          <div><div class="n" id="s-games">—</div><div class="l">games published</div></div>
          <div><div class="n" id="s-players">—</div><div class="l">ranked players</div></div>
          <div><div class="n" id="s-sale">—</div><div class="l">on sale now</div></div>
        </div>
      </div>
      <div class="hero-art"><img src="/laeb.png" alt="Laeb" /></div>
    </section>

    <section class="band">
      <div class="band-inner">
        <h2 class="section-title">Featured in the store</h2>
        <p class="section-sub">A glimpse of what is on sale today.</p>
        <div class="grid cards" id="featured"></div>
      </div>
    </section>

    <section class="band" style="background:var(--bg);border-top:none">
      <div class="band-inner">
        <h2 class="section-title">Everything in one place</h2>
        <p class="section-sub">Built as independent services, so the store stays up even when the forums are busy.</p>
        <div class="features">
          <div class="feature"><div class="ico">🎮</div><h3>Buy and gift</h3>
            <p>Pay from your wallet, or send a game to a friend with a note attached.</p></div>
          <div class="feature"><div class="ico">📈</div><h3>Trade items</h3>
            <p>A real order book. Bid above someone's ask and you still pay their price.</p></div>
          <div class="feature"><div class="ico">💬</div><h3>Talk about it</h3>
            <p>Every game gets a forum, with search, media and emoji reactions.</p></div>
          <div class="feature"><div class="ico">🎉</div><h3>Festivals</h3>
            <p>Seasonal sales, agreed with the developers who made the games.</p></div>
        </div>
      </div>
    </section>

    <footer class="landing-foot">
      <img class="brand-logo" src="/laeb-mark.png" alt="" style="height:20px;opacity:.75" />
      <span>Laeb — a microservices coursework project.</span>
      <span class="spacer"></span>
      <span>Group 3</span>
    </footer>
  </div>`);

  $('#lt', v).onclick = toggleTheme;

  // The store is public, so the landing page shows real inventory rather than mockups.
  (async () => {
    try {
      const d = await api('/catalog/games?state=Published&size=40', { auth: false });
      const all = d.items || d;
      // Prefer titles that actually have cover art, so the shop window never leads
      // with placeholder tiles.
      const withArt = all.filter(g => (g.mediaUrls || []).length);
      const items = (withArt.length >= 4 ? withArt : [...withArt, ...all]).slice(0, 4);
      const box = $('#featured', v);
      box.innerHTML = '';
      if (!items.length) { box.innerHTML = '<p class="muted">The store is being stocked.</p>'; return; }
      for (const g of items) {
        const card = gameCard(g);
        card.setAttribute('href', '#/login');
        box.appendChild(card);
      }
      hydratePrices(items, box);
      $('#s-games', v).textContent = d.total ?? items.length;
      let onSale = 0;
      await Promise.all((d.items || d).map(async g => {
        try { const p = await api(`/catalog/games/${g.gameId}/effective-price`, { auth: false });
          if (p.discountPercent) onSale++; } catch {}
      }));
      $('#s-sale', v).textContent = onSale;
    } catch { $('#featured', v).innerHTML = '<p class="muted">Store preview unavailable.</p>'; }
    try {
      const b = await api('/achievements/leaderboard?limit=50', { auth: false });
      $('#s-players', v).textContent = (Array.isArray(b) ? b.length : 0) || '—';
    } catch {}
  })();

  return v;
};

V.auth = (mode) => {
  let signup = mode === 'signup';
  const v = el(`<div class="auth">
    <aside class="auth-aside">
      <div class="top"><img src="/laeb-mark.png" alt="" /><span>Laeb</span></div>
      <div class="mid">
        <blockquote>Games worth keeping.</blockquote>
        <p class="sub">Join the players buying, gifting and trading on Laeb.</p>
      </div>
      <div class="points">
        <div><span class="tick">✓</span> Buy and gift from one wallet</div>
        <div><span class="tick">✓</span> Trade items on an open order book</div>
        <div><span class="tick">✓</span> Reviews written only by people who own the game</div>
      </div>
    </aside>

    <div class="auth-main">
      <div class="auth-form">
        <div class="mobile-mark"><img src="/laeb-mark.png" alt="Laeb" /></div>
        <h1 id="title"></h1>
        <p class="sub" id="subtitle"></p>
        <form id="f" novalidate>
          <div class="field"><label for="u">Username</label>
            <input id="u" type="text" autocomplete="username" autocapitalize="none" required /></div>
          <div class="field" id="email-field" hidden><label for="email">Email</label>
            <input id="email" type="email" autocomplete="email" /></div>
          <div class="field"><label for="p">Password</label>
            <input id="p" type="password" autocomplete="current-password" required />
            <p class="hint" id="pwhint" hidden>At least 8 characters.</p></div>
          <button class="btn primary block" type="submit" id="go"></button>
        </form>
        <div class="auth-switch" id="switch"></div>
        <div class="auth-hint">
          Trying the demo? Sign in as <code>admin</code> / <code>admin123</code>.
        </div>
      </div>
    </div>
  </div>`);

  const paint = () => {
    $('#title', v).textContent = signup ? 'Create your account' : 'Welcome back';
    $('#subtitle', v).textContent = signup
      ? 'A wallet, a library and a name on the forums.'
      : 'Sign in to your library, wallet and forums.';
    $('#go', v).textContent = signup ? 'Create account' : 'Sign in';
    $('#email-field', v).hidden = !signup;
    $('#email', v).required = signup;
    $('#pwhint', v).hidden = !signup;
    $('#p', v).setAttribute('autocomplete', signup ? 'new-password' : 'current-password');
    $('#switch', v).innerHTML = signup
      ? `Already have an account? <button type="button" id="sw">Sign in</button>`
      : `New to Laeb? <button type="button" id="sw">Create an account</button>`;
    $('#sw', v).onclick = () => {
      signup = !signup;
      history.replaceState(null, '', signup ? '#/signup' : '#/login');
      paint();
      $('#u', v).focus();
    };
  };
  paint();

  $('#f', v).onsubmit = async (e) => {
    e.preventDefault();
    const btn = $('#go', v);
    const username = $('#u', v).value.trim();
    const password = $('#p', v).value;
    if (!username || !password) return toast('Enter a username and password', 'err');
    if (signup && password.length < 8) return toast('Password must be at least 8 characters', 'err');
    btn.disabled = true;
    btn.textContent = signup ? 'Creating…' : 'Signing in…';
    try {
      if (signup) {
        await api('/identity/auth/register', { method: 'POST', auth: false,
          body: { username, email: $('#email', v).value.trim(), password } });
      }
      const r = await api('/identity/auth/login', { method: 'POST', auth: false, body: { username, password } });
      S.token = r.accessToken;
      const me = await api('/identity/auth/me');
      saveSession(r.accessToken, me);
      toast(signup ? `Welcome to Laeb, ${me.username}` : `Welcome back, ${me.username}`);
      location.hash = '#/store';
    } catch (err) {
      toast(err.message, 'err');
      btn.disabled = false;
      paint();
    }
  };

  setTimeout(() => $('#u', v)?.focus(), 30);
  return v;
};

V.store = async () => {
  const v = el(`<div>
    <div class="page-head"><div><h1>Store</h1><p class="sub">Browse and buy published games.</p></div>
      <div style="min-width:260px"><input type="search" id="q" placeholder="Search games…" /></div></div>
    <div id="list" class="grid cards"></div></div>`);
  const list = $('#list', v);
  const load = async (q) => {
    list.innerHTML = '<div class="card skeleton" style="height:180px"></div>'.repeat(3);
    try {
      const d = await api(`/catalog/games?state=Published&size=60${q ? `&q=${encodeURIComponent(q)}` : ''}`, { auth: false });
      const items = d.items || d;
      if (!items.length) { list.innerHTML = `<div class="empty" style="grid-column:1/-1"><div class="big">🔍</div>No games found.</div>`; return; }
      list.innerHTML = '';
      for (const g of items) list.appendChild(gameCard(g));
      hydratePrices(items, list);
    } catch (e) { list.innerHTML = `<div class="empty">${esc(e.message)}</div>`; }
  };
  let t; $('#q', v).oninput = (e) => { clearTimeout(t); t = setTimeout(() => load(e.target.value.trim()), 280); };
  load('');
  return v;
};

function hydratePrices(items, root) {
  // Prices are fetched per card so a festival discount shows the struck-through
  // original next to the effective price.
  items.forEach(async g => {
    try {
      const p = await api(`/catalog/games/${g.gameId}/effective-price`, { auth: false });
      const box = $(`#price-${g.gameId}`, root);
      if (!box) return;
      box.innerHTML = p.discountPercent
        ? `<span class="was">${money(p.basePriceMinor)}</span>${p.effectivePriceMinor === 0 ? 'Free' : money(p.effectivePriceMinor)}
           <span class="tag accent" style="margin-left:6px">−${p.discountPercent}%</span>`
        : (p.effectivePriceMinor === 0 ? 'Free' : money(p.effectivePriceMinor));
    } catch {}
  });
}

const gameCard = (g) => el(`<a class="card link" href="#/game/${g.gameId}">
  <div class="game-cover">${g.mediaUrls?.[0] ? `<img src="${esc(g.mediaUrls[0])}" alt="" onerror="this.remove()">` : '🎮'}</div>
  <h3 style="margin-bottom:4px">${esc(g.title)}</h3>
  <p class="sub" style="min-height:34px">${esc((g.description || '').slice(0, 70))}</p>
  <div class="row" style="margin-top:8px"><span class="price" id="price-${g.gameId}">…</span>
  <span class="spacer"></span>${g.genre ? `<span class="tag">${esc(g.genre)}</span>` : ''}</div></a>`);

V.game = async (id) => {
  const [g, price, own] = await Promise.all([
    api(`/catalog/games/${id}`, { auth: false }),
    api(`/catalog/games/${id}/effective-price`, { auth: false }).catch(() => null),
    // can-review reports ownership, so the page can offer the right action instead
    // of letting someone buy a game they already own and meet an error.
    api(`/review/games/${id}/can-review`).catch(() => ({ owns: false })),
  ]);
  const owned = !!own.owns;
  const v = el(`<div>
    <a class="btn ghost sm" href="#/store">← Store</a>
    <div class="grid two" style="margin-top:14px;align-items:start">
      <div class="stack">
        <div class="card">
          <div class="game-cover" style="aspect-ratio:16/7">${g.mediaUrls?.[0] ? `<img src="${esc(g.mediaUrls[0])}" alt="" onerror="this.remove()">` : '🎮'}</div>
          <h1>${esc(g.title)}</h1>
          <p class="sub">${esc(g.description || '')}</p>
          <div class="row" style="margin-top:12px">
            ${g.genre ? `<span class="tag">${esc(g.genre)}</span>` : ''}
            <span class="tag ${g.state === 'Published' ? 'ok' : 'warn'}">${esc(g.state)}</span>
          </div>
        </div>
        <div class="card" id="reviews"><h2>Reviews</h2><div class="muted">Loading…</div></div>
      </div>
      <div class="stack">
        <div class="card">
          <div class="row"><span class="muted">Price</span><span class="spacer"></span>
            <span class="price" style="font-size:20px" id="pr">${price ? (price.discountPercent
              ? `<span class="was">${money(price.basePriceMinor)}</span>${price.effectivePriceMinor === 0 ? 'Free' : money(price.effectivePriceMinor)}`
              : money(price.effectivePriceMinor)) : '—'}</span></div>
          ${price?.discountPercent ? `<div class="row" style="margin-top:6px"><span class="tag accent">Festival −${price.discountPercent}%</span></div>` : ''}
          <div class="divider"></div>
          <div class="stack">
            ${owned
              ? `<div class="tag ok" style="justify-content:center;padding:9px">✓ In your library</div>
                 <a class="btn block" href="#/library">Open library</a>`
              : `<button class="btn primary block" id="buy" ${g.state !== 'Published' ? 'disabled' : ''}>Buy now</button>`}
            <button class="btn block" id="gift" ${g.state !== 'Published' ? 'disabled' : ''}>🎁 Gift to a friend</button>
            <a class="btn block" href="#/forum/${id}">💬 Community forum</a>
          </div>
        </div>
      </div>
    </div></div>`);

  const buyBtn = $('#buy', v);
  if (buyBtn) buyBtn.onclick = async (e) => {
    const btn = e.target;
    btn.disabled = true;
    btn.textContent = 'Purchasing…';
    try {
      await api('/order/orders', { method: 'POST', idem: true, body: { gameId: id } });
      toast('Purchased — it is in your library');
      refreshNotifCount();
      render();                       // re-render so the panel shows the library state
    } catch (err) {
      toast(err.message, 'err');
      btn.disabled = false;
      btn.textContent = 'Buy now';
    }
  };

  $('#gift', v).onclick = () => modal({
    title: 'Gift this game',
    confirm: 'Send gift',
    body: `<div class="field"><label for="rid">Recipient</label><select id="rid"><option>Loading…</option></select></div>
           <div class="field"><label for="gmsg">Message <span class="muted">(optional)</span></label>
             <textarea id="gmsg" placeholder="Happy birthday!"></textarea>
             <p class="hint">Attaching a message adds a 0.2% surcharge to the game price.</p></div>`,
    onConfirm: async (m) => {
      const message = $('#gmsg', m).value.trim();
      const r = await api('/order/orders/gift', { method: 'POST', idem: true,
        body: { gameId: id, recipientId: $('#rid', m).value, message: message || null } });
      toast(`Gift sent — total ${money(r.totalMinor)}${r.surchargeMinor ? ` (incl. ${money(r.surchargeMinor)} message fee)` : ''}`);
    },
  }) && loadUsersInto('#rid');

  async function loadUsersInto(sel) {
    try {
      const users = await api('/identity/users');
      const s = document.querySelector(sel); if (!s) return;
      s.innerHTML = users.filter(u => (u.userId || u.id) !== S.user.userId)
        .map(u => `<option value="${u.userId || u.id}">${esc(u.username)}</option>`).join('')
        || '<option value="">No other users</option>';
    } catch {}
  }

  async function loadReviews() {
    const box = $('#reviews', v);
    try {
      const [list, sum, can] = await Promise.all([
        api(`/review/games/${id}/reviews`, { auth: false }),
        api(`/review/games/${id}/reviews/summary`, { auth: false }),
        api(`/review/games/${id}/can-review`).catch(() => ({ canReview: false, owns: false })),
      ]);
      box.innerHTML = `<div class="row"><h2 style="margin:0">Reviews</h2><span class="spacer"></span>
        ${sum.total ? `<span class="tag ok">👍 ${sum.likes}</span><span class="tag danger">👎 ${sum.dislikes}</span>` : '<span class="muted">No reviews yet</span>'}</div>
        <div id="rlist" class="stack" style="margin-top:12px"></div>
        ${can.canReview ? `<div class="divider"></div>
          <h3>Write a review</h3>
          <div class="row" style="margin-bottom:8px">
            <button class="btn sm" data-v="LIKE">👍 Recommend</button>
            <button class="btn sm" data-v="DISLIKE">👎 Not for me</button></div>
          <textarea id="rtext" placeholder="Explain your verdict (at least 10 characters)…"></textarea>
          <button class="btn primary sm" id="rsend" style="margin-top:8px" disabled>Post review</button>`
        : (can.alreadyReviewed ? '<p class="hint">You have already reviewed this game.</p>'
           : '<p class="hint">Only people who own this game can review it.</p>')}`;
      const rl = $('#rlist', box);
      rl.innerHTML = list.items.length ? '' : '<p class="muted">Be the first to review it.</p>';
      for (const r of list.items) rl.appendChild(reviewCard(r, loadReviews));

      let verdict = null;
      box.querySelectorAll('[data-v]').forEach(b => b.onclick = () => {
        verdict = b.dataset.v;
        box.querySelectorAll('[data-v]').forEach(x => x.classList.toggle('primary', x === b));
        $('#rsend', box).disabled = !verdict || $('#rtext', box).value.trim().length < 10;
      });
      const ta = $('#rtext', box);
      if (ta) ta.oninput = () => { $('#rsend', box).disabled = !verdict || ta.value.trim().length < 10; };
      const send = $('#rsend', box);
      if (send) send.onclick = async () => {
        send.disabled = true;
        try { await api(`/review/games/${id}/reviews`, { method: 'POST', body: { verdict, text: ta.value.trim() } });
          toast('Review posted'); loadReviews(); }
        catch (e) { toast(e.message, 'err'); send.disabled = false; }
      };
    } catch (e) { box.innerHTML = `<h2>Reviews</h2><p class="muted">${esc(e.message)}</p>`; }
  }
  loadReviews();
  return v;
};

const REACTIONS = ['👍', '🔥', '😂', '😮', '👎'];

function reactionBar(current, mine, onPick) {
  const wrap = el('<div class="emoji-row"></div>');
  const keys = [...new Set([...REACTIONS, ...Object.keys(current || {})])];
  for (const e of keys) {
    const n = (current || {})[e] || 0;
    if (!n && !REACTIONS.includes(e)) continue;
    const b = el(`<button class="emoji-btn ${mine === e ? 'mine' : ''}">${e}${n ? `<span class="n">${n}</span>` : ''}</button>`);
    b.onclick = () => onPick(mine === e ? null : e);
    wrap.appendChild(b);
  }
  return wrap;
}

function reviewCard(r, reload) {
  const c = el(`<div class="card" style="background:var(--surface-2)">
    <div class="row"><span class="avatar">${initials(r.authorUsername)}</span>
      <strong>${esc(r.authorUsername || 'user')}</strong>
      <span class="tag ${r.verdict === 'LIKE' ? 'ok' : 'danger'}">${r.verdict === 'LIKE' ? '👍 Recommends' : '👎 Not recommended'}</span>
      <span class="spacer"></span><span class="muted" style="font-size:12px">${when(r.createdAt)}</span></div>
    <p style="margin:10px 0">${esc(r.text)}</p><div data-react></div></div>`);
  c.querySelector('[data-react]').appendChild(reactionBar(r.reactions, r.myReaction, async (emoji) => {
    try {
      if (emoji) await api(`/review/reviews/${r.reviewId}/reactions`, { method: 'POST', body: { emoji } });
      else await api(`/review/reviews/${r.reviewId}/reactions`, { method: 'DELETE' });
      reload();
    } catch (e) { toast(e.message, 'err'); }
  }));
  return c;
}

V.library = async () => {
  const [lib, orders] = await Promise.all([api('/order/library/me'), api('/order/orders/me')]);
  const titles = {};
  await Promise.all(lib.items.map(async e => {
    try { titles[e.gameId] = (await api(`/catalog/games/${e.gameId}`, { auth: false })).title; } catch {}
  }));
  const v = el(`<div><div class="page-head"><div><h1>Library</h1>
    <p class="sub">${lib.total} game${lib.total === 1 ? '' : 's'} you own.</p></div></div>
    <div class="grid cards" id="lib"></div>
    <h2 style="margin-top:32px">Purchase history</h2>
    <div class="card table-wrap"><table><thead><tr><th>Game</th><th>Type</th><th>Total</th><th>Status</th><th>When</th><th></th></tr></thead>
    <tbody id="orders"></tbody></table></div></div>`);
  const libBox = $('#lib', v);
  libBox.innerHTML = lib.items.length ? '' : `<div class="empty" style="grid-column:1/-1"><div class="big">📚</div>Your library is empty. <a href="#/store" style="color:var(--accent)">Visit the store</a>.</div>`;
  for (const e of lib.items) {
    libBox.appendChild(el(`<a class="card link" href="#/game/${e.gameId}">
      <div class="game-cover">🎮</div><h3>${esc(titles[e.gameId] || 'Game')}</h3>
      <p class="sub">Added ${when(e.grantedAt)}</p></a>`));
  }
  const tb = $('#orders', v);
  tb.innerHTML = orders.items.length ? '' : '<tr><td colspan="6" class="muted">No purchases yet.</td></tr>';
  for (const o of orders.items) {
    const refundable = o.status === 'COMPLETED' && o.refundableUntil && new Date(o.refundableUntil) > new Date();
    const tr = el(`<tr><td>${esc(titles[o.gameId] || o.gameId.slice(0, 8))}</td>
      <td>${o.isGift ? '🎁 Gift' : 'Purchase'}</td><td class="price">${money(o.totalMinor)}</td>
      <td><span class="tag ${o.status === 'COMPLETED' ? 'ok' : o.status === 'REFUNDED' ? 'warn' : 'danger'}">${esc(o.status)}</span></td>
      <td class="muted">${when(o.createdAt)}</td>
      <td>${refundable ? '<button class="btn sm danger" data-r>Refund</button>' : ''}</td></tr>`);
    const rb = tr.querySelector('[data-r]');
    if (rb) rb.onclick = () => modal({
      title: 'Request a refund', danger: true, confirm: 'Refund',
      body: `<p>Refund <strong>${esc(titles[o.gameId] || 'this game')}</strong> for ${money(o.totalMinor)}?</p>
             <p class="hint">Refunds are available for 12 hours after purchase. The game leaves your library and the money returns to your wallet.</p>`,
      onConfirm: async () => { await api(`/order/orders/${o.id}/refund`, { method: 'POST' });
        toast('Refunded to your wallet'); render(); },
    });
    tb.appendChild(tr);
  }
  return v;
};

V.wallet = async () => {
  const [w, ledger] = await Promise.all([api('/wallet/wallets/me'), api('/wallet/wallets/me/ledger?limit=25')]);
  const rows = ledger.items || ledger || [];
  const v = el(`<div><div class="page-head"><div><h1>Wallet</h1>
      <p class="sub">Every movement is recorded in an append-only ledger.</p></div></div>
    <div class="grid two" style="align-items:start">
      <div class="card pad-lg">
        <p class="sub">Available balance</p>
        <div style="font-size:38px;font-weight:650;letter-spacing:-.02em">${money(w.balanceMinor)}</div>
        <div class="row" style="margin-top:16px">
          <button class="btn primary" id="topup">Top up</button>
          <button class="btn" id="redeem">Redeem gift card</button></div>
      </div>
      <div class="card"><h2>Recent activity</h2><div class="table-wrap"><table>
        <thead><tr><th>Reason</th><th>Amount</th><th>When</th></tr></thead><tbody>
        ${rows.length ? rows.map(e => `<tr><td>${esc(e.reason || '—')}</td>
          <td class="price" style="color:${e.direction === 'CREDIT' ? 'var(--ok)' : 'var(--danger)'}">
          ${e.direction === 'CREDIT' ? '+' : '−'}${money(e.amountMinor)}</td>
          <td class="muted">${when(e.createdAt)}</td></tr>`).join('')
          : '<tr><td colspan="3" class="muted">No activity yet.</td></tr>'}
      </tbody></table></div></div></div></div>`);

  $('#topup', v).onclick = () => modal({
    title: 'Top up your wallet', confirm: 'Continue to payment',
    body: `<div class="field"><label for="amt">Amount</label><input id="amt" type="number" min="1" step="1" value="100" />
      <p class="hint">You are redirected to the payment provider. Card details never reach Laeb.</p></div>`,
    onConfirm: async (m) => {
      const amountMinor = Math.round(parseFloat($('#amt', m).value) * 100);
      if (!amountMinor || amountMinor < 1) throw new Error('Enter a valid amount');
      await api('/wallet/topups/initiate', { method: 'POST', idem: true, body: { amountMinor } });
      toast('Payment authorised — balance updates in a moment');
      setTimeout(render, 1500);
    },
  });
  $('#redeem', v).onclick = () => modal({
    title: 'Redeem a gift card', confirm: 'Redeem',
    body: `<div class="field"><label for="code">Gift card code</label><input id="code" placeholder="XXXX-XXXX-XXXX-XXXX" /></div>`,
    onConfirm: async (m) => {
      const r = await api('/wallet/giftcards/redeem', { method: 'POST', idem: true, body: { code: $('#code', m).value.trim() } });
      toast(`Added ${money(r.amountMinor || 0)} to your wallet`); render();
    },
  });
  return v;
};

V.profile = async (uid) => {
  const id = uid || S.user.userId;
  const mine = id === S.user.userId;
  // Your own profile goes through /profiles/me, which creates the row on demand.
  // A user who has just registered may reach this page before the user.registered
  // projection lands, and /profiles/{id} would 404 on their very first visit.
  const p = mine
    ? await api('/profile/profiles/me')
    : await api(`/profile/profiles/${id}`, { auth: false });
  const a = p.achievements || { level: 1, totalXp: 0, unlockedCount: 0, recent: [] };
  const v = el(`<div>
    <div class="card pad-lg">
      <div class="row" style="gap:16px">
        <span class="avatar" style="width:64px;height:64px;font-size:22px">
          ${p.avatarUrl ? `<img src="${esc(p.avatarUrl)}" style="width:100%;height:100%;border-radius:50%;object-fit:cover" onerror="this.remove()">` : initials(p.username)}</span>
        <div>
          <h1 style="margin:0">${esc(p.displayName || p.username)}</h1>
          <div class="row" style="margin-top:4px">
            <span class="muted">@${esc(p.username)}</span>
            <span class="tag ${p.online ? 'ok' : ''}"><span class="dot ${p.online ? 'online' : ''}"></span>${p.online ? 'Online' : 'Offline'}</span>
            <span class="tag accent">Level ${a.level} · ${a.totalXp} XP</span>
          </div>
          ${p.bio ? `<p class="sub" style="margin-top:8px">${esc(p.bio)}</p>` : ''}
        </div>
        <span class="spacer"></span>
        ${mine ? '<button class="btn" id="edit">Edit profile</button>' : ''}
      </div>
    </div>
    <div class="grid two" style="margin-top:16px;align-items:start">
      <div class="card"><h2>Games owned <span class="muted">(${p.purchasedGames.length})</span></h2>
        ${p.purchasedGames.length ? `<div class="stack">${p.purchasedGames.map(g =>
          `<a class="row" href="#/game/${g.gameId}"><span>🎮</span><span>${esc(g.title || 'Game')}</span>
           <span class="spacer"></span>${g.isGift ? '<span class="tag">🎁 gift</span>' : ''}</a>`).join('')}</div>`
          : '<p class="muted">No games yet.</p>'}</div>
      <div class="card"><h2>Top posts <span class="muted">(best 5, all forums)</span></h2>
        ${p.topPosts.length ? `<div class="stack">${p.topPosts.map(t =>
          `<a class="row" href="#/forum/${t.gameId}"><span>💬</span><span>${esc(t.title || 'Post')}</span>
           <span class="spacer"></span><span class="tag">🔥 ${t.reactionCount} · 💬 ${t.commentCount}</span></a>`).join('')}</div>`
          : '<p class="muted">No posts yet.</p>'}</div>
    </div>
    ${a.recent?.length ? `<div class="card" style="margin-top:16px"><h2>Recent badges</h2>
      <div class="row">${a.recent.map(x => `<span class="tag accent">${x.icon || '🏅'} ${esc(x.title)}</span>`).join('')}</div></div>` : ''}
  </div>`);

  const eb = $('#edit', v);
  if (eb) eb.onclick = () => modal({
    title: 'Edit profile', confirm: 'Save',
    body: `<div class="field"><label for="dn">Display name</label><input id="dn" value="${esc(p.displayName || '')}" /></div>
      <div class="field"><label for="av">Avatar</label><input id="av" type="file" accept="image/*" />
        <p class="hint">Uploaded straight to object storage — the file never passes through our services.</p></div>
      <div class="field"><label for="bio">Bio</label><textarea id="bio">${esc(p.bio || '')}</textarea></div>`,
    onConfirm: async (m) => {
      let avatarUrl = p.avatarUrl;
      const f = $('#av', m).files[0];
      if (f) avatarUrl = await uploadFile(f);
      await api('/profile/profiles/me', { method: 'PUT',
        body: { displayName: $('#dn', m).value.trim(), avatarUrl, bio: $('#bio', m).value.trim() } });
      toast('Profile updated'); render();
    },
  });
  return v;
};

/* Presigned upload: ask Media for a URL, PUT the bytes straight to object storage. */
async function uploadFile(file) {
  const t = await api('/media/upload-url', { method: 'POST', body: { filename: file.name, contentType: file.type } });
  const put = await fetch(t.uploadUrl, { method: 'PUT', body: file, headers: { 'Content-Type': file.type } });
  if (!put.ok) throw new Error('Upload failed');
  return location.origin + t.publicUrl;
}

V.forum = async (gameId) => {
  const v = el(`<div>
    <div class="page-head"><div><h1>Forum</h1><p class="sub" id="bname">Loading…</p></div>
      <div class="row"><input type="search" id="q" placeholder="Search posts…" style="min-width:220px" />
        <button class="btn primary" id="new">New post</button></div></div>
    <div id="posts" class="stack"></div></div>`);
  try {
    const b = await api(`/forum/boards/${gameId}`, { auth: false });
    $('#bname', v).textContent = `${b.title} · ${b.postCount} post${b.postCount === 1 ? '' : 's'}`;
  } catch { $('#bname', v).textContent = 'Community discussion'; }

  const load = async (q) => {
    const box = $('#posts', v);
    box.innerHTML = '<div class="card skeleton" style="height:90px"></div>'.repeat(2);
    try {
      const d = await api(`/forum/boards/${gameId}/posts?limit=30${q ? `&q=${encodeURIComponent(q)}` : ''}`);
      box.innerHTML = d.items.length ? '' : `<div class="empty"><div class="big">💬</div>${q ? 'No posts match that search.' : 'No posts yet — start the conversation.'}</div>`;
      for (const p of d.items) box.appendChild(postCard(p, () => load(q)));
    } catch (e) { box.innerHTML = `<div class="empty">${esc(e.message)}</div>`; }
  };
  let t; $('#q', v).oninput = e => { clearTimeout(t); t = setTimeout(() => load(e.target.value.trim()), 280); };
  $('#new', v).onclick = () => modal({
    title: 'New post', confirm: 'Publish',
    body: `<div class="field"><label for="pt">Title</label><input id="pt" /></div>
      <div class="field"><label for="pb">Body</label><textarea id="pb"></textarea></div>
      <div class="field"><label for="pm">Attach media <span class="muted">(optional)</span></label><input id="pm" type="file" accept="image/*,video/mp4" /></div>`,
    onConfirm: async (m) => {
      const f = $('#pm', m).files[0];
      const mediaUrls = f ? [await uploadFile(f)] : [];
      await api(`/forum/boards/${gameId}/posts`, { method: 'POST',
        body: { title: $('#pt', m).value.trim(), body: $('#pb', m).value.trim(), mediaUrls } });
      toast('Posted'); load('');
    },
  });
  load('');
  return v;
};

function postCard(p, reload) {
  const c = el(`<div class="card">
    <div class="row"><span class="avatar">${initials(p.authorUsername)}</span>
      <strong>${esc(p.authorUsername || 'user')}</strong>
      <span class="spacer"></span><span class="muted" style="font-size:12px">${when(p.createdAt)}</span>
      ${p.authorId === S.user?.userId ? '<button class="btn ghost sm" data-del>Delete</button>' : ''}</div>
    <h3 style="margin:10px 0 4px;font-size:16px">${esc(p.title)}</h3>
    <p style="margin:0 0 10px;white-space:pre-wrap">${esc(p.body)}</p>
    ${(p.mediaUrls || []).map(u => `<img src="${esc(u)}" style="max-width:100%;border-radius:8px;margin-bottom:10px" onerror="this.remove()">`).join('')}
    <div class="row"><div data-react></div><span class="spacer"></span>
      <button class="btn ghost sm" data-c>💬 ${p.commentCount} comment${p.commentCount === 1 ? '' : 's'}</button></div>
    <div data-comments hidden></div></div>`);

  c.querySelector('[data-react]').appendChild(reactionBar(p.reactions, p.myReaction, async (emoji) => {
    try {
      if (emoji) await api(`/forum/posts/${p.postId}/reactions`, { method: 'POST', body: { emoji } });
      else await api(`/forum/posts/${p.postId}/reactions`, { method: 'DELETE' });
      reload();
    } catch (e) { toast(e.message, 'err'); }
  }));

  const del = c.querySelector('[data-del]');
  if (del) del.onclick = () => modal({ title: 'Delete post', danger: true, confirm: 'Delete',
    body: '<p>This removes the post and its comments permanently.</p>',
    onConfirm: async () => { await api(`/forum/posts/${p.postId}`, { method: 'DELETE' }); toast('Post deleted'); reload(); } });

  const cbox = c.querySelector('[data-comments]');
  c.querySelector('[data-c]').onclick = async () => {
    if (!cbox.hidden) { cbox.hidden = true; return; }
    cbox.hidden = false; cbox.innerHTML = '<p class="muted">Loading…</p>';
    const d = await api(`/forum/posts/${p.postId}/comments`, { auth: false });
    cbox.innerHTML = `<div class="divider"></div>
      <div class="stack" style="margin-bottom:10px">${d.items.map(x =>
        `<div class="row" style="align-items:flex-start"><span class="avatar" style="width:24px;height:24px;font-size:10px">${initials(x.authorUsername)}</span>
         <div><strong style="font-size:13px">${esc(x.authorUsername || 'user')}</strong>
         <span class="muted" style="font-size:11px"> ${when(x.createdAt)}</span>
         <p style="margin:2px 0">${esc(x.body)}</p></div></div>`).join('') || '<p class="muted">No comments yet.</p>'}</div>
      <div class="row"><input id="cin-${p.postId}" placeholder="Write a comment…" /><button class="btn sm primary" data-send>Send</button></div>`;
    cbox.querySelector('[data-send]').onclick = async () => {
      const inp = $(`#cin-${p.postId}`, cbox);
      if (!inp.value.trim()) return;
      try { await api(`/forum/posts/${p.postId}/comments`, { method: 'POST', body: { body: inp.value.trim() } });
        toast('Comment added'); reload(); } catch (e) { toast(e.message, 'err'); }
    };
  };
  return c;
}

V.market = async () => {
  const inv = await api('/trading/inventory/me');
  const items = Array.isArray(inv) ? inv : (inv.items || []);
  const v = el(`<div><div class="page-head"><div><h1>Marketplace</h1>
    <p class="sub">Buy and sell in-game items. Orders match every 5 minutes at the seller's price.</p></div>
    ${has('ADMIN') ? '<button class="btn" id="cycle">Run matching cycle now</button>' : ''}</div>
    <h2>Your inventory</h2><div class="grid cards" id="inv"></div>
    <h2 style="margin-top:28px">Recent trades</h2><div class="card table-wrap"><table>
      <thead><tr><th>Item</th><th>Price</th><th>Qty</th><th>Status</th><th>When</th></tr></thead>
      <tbody id="trades"><tr><td colspan="5" class="muted">Loading…</td></tr></tbody></table></div></div>`);

  const ib = $('#inv', v);
  ib.innerHTML = items.length ? '' : `<div class="empty" style="grid-column:1/-1"><div class="big">🎒</div>No items yet — developers grant them to players.</div>`;
  for (const h of items) {
    const card = el(`<div class="card"><div class="game-cover" style="font-size:26px">🎁</div>
      <h3>${esc(h.itemName || h.name || 'Item')}</h3>
      <p class="sub">Owned: <strong>${h.quantity ?? 0}</strong>${h.reserved ? ` · ${h.reserved} reserved` : ''}</p>
      <div class="row" style="margin-top:10px"><button class="btn sm" data-sell>Sell</button>
        <button class="btn sm" data-book>Order book</button></div></div>`);
    card.querySelector('[data-sell]').onclick = () => modal({
      title: 'Create a sell order', confirm: 'List for sale',
      body: `<div class="field"><label>Price each</label><input id="sp" type="number" min="0.01" step="0.01" value="10" /></div>
             <div class="field"><label>Quantity</label><input id="sq" type="number" min="1" value="1" /></div>`,
      onConfirm: async (m) => {
        await api('/trading/orders/sell', { method: 'POST', body: { itemId: h.itemId,
          priceMinor: Math.round(parseFloat($('#sp', m).value) * 100), quantity: parseInt($('#sq', m).value, 10) } });
        toast('Sell order placed'); render();
      },
    });
    card.querySelector('[data-book]').onclick = async () => {
      const b = await api(`/trading/items/${h.itemId}/orderbook`, { auth: false }).catch(() => null);
      modal({ title: 'Order book', confirm: 'Place buy order',
        body: `<div class="grid two"><div><h3>Buy orders</h3>${(b?.buys || []).map(x => `<div class="row"><span class="price">${money(x.priceMinor)}</span><span class="spacer"></span><span class="muted">×${x.quantity}</span></div>`).join('') || '<p class="muted">None</p>'}</div>
          <div><h3>Sell orders</h3>${(b?.sells || []).map(x => `<div class="row"><span class="price">${money(x.priceMinor)}</span><span class="spacer"></span><span class="muted">×${x.quantity}</span></div>`).join('') || '<p class="muted">None</p>'}</div></div>
          <div class="divider"></div>
          <div class="field"><label>Your bid (each)</label><input id="bp" type="number" min="0.01" step="0.01" value="12" /></div>
          <div class="field"><label>Quantity</label><input id="bq" type="number" min="1" value="1" /></div>
          <p class="hint">If your bid is above someone's ask, you pay <em>their</em> lower price.</p>`,
        onConfirm: async (m) => {
          await api('/trading/orders/buy', { method: 'POST', body: { itemId: h.itemId,
            priceMinor: Math.round(parseFloat($('#bp', m).value) * 100), quantity: parseInt($('#bq', m).value, 10) } });
          toast('Buy order placed');
        } });
    };
    ib.appendChild(card);
  }

  const cy = $('#cycle', v);
  if (cy) cy.onclick = async () => {
    cy.disabled = true;
    try { await api('/trading/internal/run-match-cycle', { method: 'POST' }); toast('Matching cycle complete'); render(); }
    catch (e) { toast(e.message, 'err'); cy.disabled = false; }
  };

  api('/trading/trades?limit=20').then(d => {
    const list = Array.isArray(d) ? d : (d.items || []);
    $('#trades', v).innerHTML = list.length ? list.map(t =>
      `<tr><td class="mono">${esc((t.itemId || '').slice(0, 8))}</td><td class="price">${money(t.priceMinor)}</td>
       <td>${t.quantity}</td><td><span class="tag ${t.status === 'SETTLED' ? 'ok' : 'warn'}">${esc(t.status)}</span></td>
       <td class="muted">${when(t.createdAt)}</td></tr>`).join('')
      : '<tr><td colspan="5" class="muted">No trades yet.</td></tr>';
  }).catch(() => { $('#trades', v).innerHTML = '<tr><td colspan="5" class="muted">Unavailable.</td></tr>'; });
  return v;
};

V.festivals = async () => {
  const fs = await api('/festival/festivals', { auth: false }).catch(() => []);
  const list = Array.isArray(fs) ? fs : (fs.items || []);
  const v = el(`<div><div class="page-head"><div><h1>Festivals</h1>
    <p class="sub">Seasonal sales. Discounts apply automatically at checkout.</p></div></div>
    <div class="grid cards">${list.length ? list.map(f => `<div class="card">
      <div class="row"><h3 style="margin:0">${esc(f.name)}</h3><span class="spacer"></span>
      <span class="tag ${f.status === 'ACTIVE' ? 'ok' : ''}">${esc(f.status || '')}</span></div>
      <p class="sub">${esc(f.description || '')}</p>
      <p class="hint">${f.startsAt ? new Date(f.startsAt).toLocaleDateString() : ''} → ${f.endsAt ? new Date(f.endsAt).toLocaleDateString() : ''}</p>
      </div>`).join('') : `<div class="empty" style="grid-column:1/-1"><div class="big">🎉</div>No festivals right now.</div>`}</div></div>`);
  return v;
};

V.achievements = async () => {
  const [me, board] = await Promise.all([
    api('/achievements/me'),
    api('/achievements/leaderboard?limit=10', { auth: false }).catch(() => []),
  ]);
  const v = el(`<div><div class="page-head"><div><h1>Badges</h1>
      <p class="sub">Level ${me.level} · ${me.totalXp} XP · ${me.unlockedCount}/${me.totalCount} unlocked</p></div></div>
    <div class="grid two" style="align-items:start">
      <div class="stack">
        <div class="card"><h2>Unlocked</h2>${me.unlocked.length ? `<div class="grid" style="grid-template-columns:repeat(auto-fill,minmax(150px,1fr))">
          ${me.unlocked.map(a => `<div class="card" style="background:var(--accent-soft);border-color:transparent">
            <div style="font-size:24px">${a.icon || '🏅'}</div><strong>${esc(a.title)}</strong>
            <p class="hint">${esc(a.description)}</p></div>`).join('')}</div>` : '<p class="muted">None yet — buy a game to start.</p>'}</div>
        <div class="card"><h2>Locked</h2><div class="stack">${me.locked.map(a => `<div class="row">
          <span style="opacity:.4;font-size:18px">${a.icon || '🏅'}</span>
          <div style="flex:1"><strong>${esc(a.title)}</strong><p class="hint" style="margin:0">${esc(a.description)}</p></div>
          <span class="tag">${a.progress}/${a.target}</span></div>`).join('')}</div></div>
      </div>
      <div class="card"><h2>Leaderboard</h2><div class="table-wrap"><table>
        <thead><tr><th>#</th><th>Player</th><th>XP</th><th>Level</th></tr></thead><tbody>
        ${(board || []).map(r => `<tr><td>${r.rank}</td><td class="mono">${esc((r.userId || '').slice(0, 8))}</td>
          <td>${r.totalXp}</td><td>${r.level}</td></tr>`).join('') || '<tr><td colspan="4" class="muted">Empty.</td></tr>'}
      </tbody></table></div></div>
    </div></div>`);
  return v;
};

V.notifications = async () => {
  const d = await api('/notification/notifications/me?limit=50');
  const v = el(`<div><div class="page-head"><div><h1>Notifications</h1>
      <p class="sub">${d.unread} unread of ${d.total}</p></div>
      ${d.unread ? '<button class="btn" id="all">Mark all read</button>' : ''}</div>
    <div class="stack">${d.items.length ? d.items.map(n => `<div class="card" style="${n.read ? 'opacity:.65' : ''}">
      <div class="row"><strong>${esc(n.title)}</strong><span class="spacer"></span>
      ${!n.read ? '<span class="tag accent">new</span>' : ''}<span class="muted" style="font-size:12px">${when(n.createdAt)}</span></div>
      <p style="margin:6px 0 0">${esc(n.body)}</p></div>`).join('')
      : `<div class="empty"><div class="big">🔔</div>Nothing yet.</div>`}</div></div>`);
  const a = $('#all', v);
  if (a) a.onclick = async () => { await api('/notification/notifications/read-all', { method: 'POST' }); toast('All marked read'); render(); };
  return v;
};

V.developer = async () => {
  const [mine, pending] = await Promise.all([
    api('/catalog/games/mine').catch(() => ({ items: [] })),
    api('/festival/festivals/entries/pending').catch(() => []),
  ]);
  const games = mine.items || mine || [];
  const pend = Array.isArray(pending) ? pending : (pending.items || []);
  const v = el(`<div><div class="page-head"><div><h1>Developer</h1>
      <p class="sub">Submit games, set prices, and manage in-game items.</p></div>
      <button class="btn primary" id="submit">Submit a game</button></div>
    ${pend.length ? `<div class="card" style="margin-bottom:16px;border-color:var(--warn)">
      <h2>Festival invitations awaiting your approval</h2><div class="stack" id="pend"></div></div>` : ''}
    <div class="grid cards" id="games"></div></div>`);

  const gb = $('#games', v);
  gb.innerHTML = games.length ? '' : `<div class="empty" style="grid-column:1/-1"><div class="big">🛠️</div>No games yet.</div>`;
  const STATES = ['Submitted', 'UnderReview', 'PriceSuggested', 'PriceProposed', 'Published'];
  for (const g of games) {
    const i = STATES.indexOf(g.state);
    const card = el(`<div class="card"><div class="game-cover">🎮</div>
      <h3>${esc(g.title)}</h3>
      <div class="steps" style="margin:8px 0">${STATES.map((s, n) =>
        `<span class="step ${g.state === s ? 'now' : n < i ? 'done' : ''}">${s}</span>`).join('')}</div>
      ${g.state === 'Rejected' ? '<span class="tag danger">Rejected</span>' : ''}
      <p class="sub">${g.basePriceMinor != null ? `Price ${money(g.basePriceMinor)}` : g.suggestedPriceMinor != null ? `Suggested ${money(g.suggestedPriceMinor)}` : 'No price yet'}</p>
      <div class="row" style="margin-top:10px">
        ${g.state === 'PriceSuggested' ? '<button class="btn sm primary" data-price>Set my price</button>' : ''}
        ${g.state === 'Rejected' ? '<button class="btn sm" data-resub>Resubmit</button>' : ''}
        ${g.state === 'Published' ? '<button class="btn sm" data-item>Add item</button>' : ''}
        ${g.state === 'Published' ? `<a class="btn sm" href="#/game/${g.gameId}">View</a>` : ''}
      </div></div>`);
    const pb = card.querySelector('[data-price]');
    if (pb) pb.onclick = () => modal({ title: 'Set your price', confirm: 'Submit price',
      body: `<p class="sub">Support suggested <strong>${money(g.suggestedPriceMinor)}</strong>. You decide the final price.</p>
             <div class="field"><label>Your price</label><input id="pp" type="number" min="0" step="0.01" value="${(g.suggestedPriceMinor || 0) / 100}" /></div>`,
      onConfirm: async (m) => { await api(`/catalog/games/${g.gameId}/price`, { method: 'POST',
        body: { priceMinor: Math.round(parseFloat($('#pp', m).value) * 100) } }); toast('Price submitted for publishing'); render(); } });
    const rb = card.querySelector('[data-resub]');
    if (rb) rb.onclick = async () => { await api(`/catalog/games/${g.gameId}/resubmit`, { method: 'POST' }); toast('Resubmitted'); render(); };
    const ib = card.querySelector('[data-item]');
    if (ib) ib.onclick = () => modal({ title: 'Define an in-game item', confirm: 'Create',
      body: `<div class="field"><label>Name</label><input id="iname" /></div>
             <div class="field"><label>Description</label><input id="idesc" /></div>
             <p class="hint">Items have no default price — players set prices in the marketplace.</p>`,
      onConfirm: async (m) => {
        const it = await api(`/trading/games/${g.gameId}/items`, { method: 'POST',
          body: { name: $('#iname', m).value.trim(), description: $('#idesc', m).value.trim() } });
        toast('Item created'); grantModal(it.itemId || it.id);
      } });
    gb.appendChild(card);
  }

  const pbx = $('#pend', v);
  if (pbx) for (const e of pend) {
    const row = el(`<div class="row"><span>🎉 ${esc(e.festivalName || e.festivalId?.slice(0, 8) || 'Festival')}</span>
      <span class="tag accent">−${e.discountPercent}%</span><span class="spacer"></span>
      <button class="btn sm primary" data-ok>Approve</button><button class="btn sm danger" data-no>Decline</button></div>`);
    row.querySelector('[data-ok]').onclick = async () => {
      await api(`/festival/festivals/${e.festivalId}/entries/${e.gameId}/approve`, { method: 'POST' });
      toast('Participation approved'); render();
    };
    row.querySelector('[data-no]').onclick = async () => {
      await api(`/festival/festivals/${e.festivalId}/entries/${e.gameId}/reject`, { method: 'POST' });
      toast('Declined'); render();
    };
    pbx.appendChild(row);
  }

  $('#submit', v).onclick = () => modal({ title: 'Submit a game for review', confirm: 'Submit',
    body: `<div class="field"><label>Title</label><input id="gt" /></div>
      <div class="field"><label>Description</label><textarea id="gd"></textarea></div>
      <div class="field"><label>Genre</label><input id="gg" placeholder="action" /></div>
      <div class="field"><label>Cover image <span class="muted">(optional)</span></label><input id="gm" type="file" accept="image/*" /></div>`,
    onConfirm: async (m) => {
      const f = $('#gm', m).files[0];
      const mediaUrls = f ? [await uploadFile(f)] : [];
      await api('/catalog/games', { method: 'POST', body: { title: $('#gt', m).value.trim(),
        description: $('#gd', m).value.trim(), genre: $('#gg', m).value.trim() || null, mediaUrls } });
      toast('Submitted for review'); render();
    } });

  function grantModal(itemId) {
    modal({ title: 'Distribute this item', confirm: 'Distribute',
      body: `<div class="field"><label>Who receives it</label><select id="rm">
          <option value="RANDOM">A random set of players</option><option value="EXPLICIT">Everyone</option></select></div>
        <div class="field"><label>How many players</label><input id="uc" type="number" min="1" value="3" /></div>
        <div class="field"><label>Quantity each</label><select id="qm">
          <option value="FIXED">Fixed</option><option value="RANDOM">Random</option></select></div>
        <div class="field"><label>Amount (or max if random)</label><input id="qn" type="number" min="1" value="5" /></div>`,
      onConfirm: async (m) => {
        const mode = $('#rm', m).value, qmode = $('#qm', m).value, n = parseInt($('#qn', m).value, 10);
        const body = { recipientMode: mode, quantityMode: qmode };
        if (mode === 'RANDOM') body.userCount = parseInt($('#uc', m).value, 10);
        else body.userIds = (await api('/identity/users')).map(u => u.userId || u.id);
        if (qmode === 'FIXED') body.quantity = n; else { body.minQuantity = 1; body.maxQuantity = n; }
        await api(`/trading/items/${itemId}/grants`, { method: 'POST', body });
        toast('Items distributed'); render();
      } });
  }
  return v;
};

// The states a game passes through before it is on sale. Support acts on all of
// them; Published games have left the queue.
const REVIEW_STATES = ['Submitted', 'UnderReview', 'PriceSuggested', 'PriceProposed', 'Rejected'];

V.support = async () => {
  // GET /catalog/games defaults to state=Published, so asking without a state and
  // filtering client-side returned an empty queue no matter how many games were
  // waiting. Ask for each pending state explicitly instead.
  const pages = await Promise.all(
    REVIEW_STATES.map(st => api(`/catalog/games?state=${st}&size=100`, { auth: false })
      .catch(() => ({ items: [] })))
  );
  const byState = {};
  pages.forEach((d, i) => { byState[REVIEW_STATES[i]] = (d.items || d || []); });
  // Order the queue the way Support works through it: newest submissions first.
  const games = REVIEW_STATES.flatMap(st => byState[st]);
  const v = el(`<div><div class="page-head"><div><h1>Support</h1>
    <p class="sub">Review submissions, suggest prices, and publish.</p></div></div>
    <div class="grid cards" id="q"></div></div>`);
  const box = $('#q', v);
  box.innerHTML = games.length ? '' : `<div class="empty" style="grid-column:1/-1"><div class="big">✅</div>
    Nothing awaiting review — no games are Submitted, UnderReview, PriceSuggested,
    PriceProposed or Rejected.</div>`;
  for (const g of games) {
    const card = el(`<div class="card"><h3>${esc(g.title)}</h3>
      <p class="sub">${esc((g.description || '').slice(0, 90))}</p>
      <div class="row" style="margin:8px 0"><span class="tag warn">${esc(g.state)}</span>
        ${g.basePriceMinor != null ? `<span class="price">${money(g.basePriceMinor)}</span>` : ''}</div>
      <div class="row">
        ${g.state === 'Submitted' ? '<button class="btn sm" data-start>Start review</button>' : ''}
        ${g.state === 'UnderReview' ? '<button class="btn sm primary" data-app>Approve + suggest price</button><button class="btn sm danger" data-rej>Reject</button>' : ''}
        ${g.state === 'PriceProposed' ? '<button class="btn sm primary" data-pub>Publish</button>' : ''}
      </div></div>`);
    const q = (s) => card.querySelector(s);
    if (q('[data-start]')) q('[data-start]').onclick = async () => { await api(`/catalog/games/${g.gameId}/review/start`, { method: 'POST' }); toast('Review started'); render(); };
    if (q('[data-app]')) q('[data-app]').onclick = () => modal({ title: 'Approve and suggest a price', confirm: 'Approve',
      body: `<div class="field"><label>Suggested price</label><input id="sp" type="number" min="0" step="0.01" value="20" /></div>
             <div class="field"><label>Note</label><input id="sn" placeholder="Looks good" /></div>
             <p class="hint">The developer sets the final price; this is only a suggestion.</p>`,
      onConfirm: async (m) => { await api(`/catalog/games/${g.gameId}/review/approve`, { method: 'POST',
        body: { suggestedPriceMinor: Math.round(parseFloat($('#sp', m).value) * 100), note: $('#sn', m).value } });
        toast('Approved with a suggested price'); render(); } });
    if (q('[data-rej]')) q('[data-rej]').onclick = () => modal({ title: 'Reject submission', danger: true, confirm: 'Reject',
      body: `<div class="field"><label>Reason</label><textarea id="rn"></textarea></div>`,
      onConfirm: async (m) => { await api(`/catalog/games/${g.gameId}/review/reject`, { method: 'POST', body: { note: $('#rn', m).value } });
        toast('Rejected'); render(); } });
    if (q('[data-pub]')) q('[data-pub]').onclick = async () => {
      await api(`/catalog/games/${g.gameId}/publish`, { method: 'POST' }); toast('Published to the store'); render(); };
    box.appendChild(card);
  }
  return v;
};

V.admin = async () => {
  const [users, reqs] = await Promise.all([
    api('/identity/users').catch(() => []),
    api('/identity/role-requests?status=PENDING').catch(() => []),
  ]);
  const v = el(`<div><div class="page-head"><div><h1>Admin</h1>
      <p class="sub">Roles, festivals and gift cards.</p></div>
      <div class="row"><button class="btn" id="gc">Generate gift cards</button>
      <button class="btn primary" id="fest">Create festival</button></div></div>
    ${reqs.length ? `<div class="card" style="margin-bottom:16px"><h2>Pending role requests</h2><div class="stack" id="reqs"></div></div>` : ''}
    <div class="card"><h2>Users</h2><div class="table-wrap"><table>
      <thead><tr><th>User</th><th>Roles</th><th>Grant</th></tr></thead><tbody id="ut"></tbody></table></div></div></div>`);

  const rb = $('#reqs', v);
  if (rb) for (const r of reqs) {
    const row = el(`<div class="row"><span class="mono">${esc((r.userId || '').slice(0, 8))}</span>
      <span class="tag accent">${esc(r.requestedRole || r.role)}</span><span class="spacer"></span>
      <button class="btn sm primary" data-a>Approve</button><button class="btn sm" data-r>Reject</button></div>`);
    row.querySelector('[data-a]').onclick = async () => { await api(`/identity/role-requests/${r.requestId || r.id}/approve`, { method: 'POST' }); toast('Approved'); render(); };
    row.querySelector('[data-r]').onclick = async () => { await api(`/identity/role-requests/${r.requestId || r.id}/reject`, { method: 'POST' }); toast('Rejected'); render(); };
    rb.appendChild(row);
  }

  const ut = $('#ut', v);
  ut.innerHTML = '';
  for (const u of users) {
    const uid = u.userId || u.id;
    const tr = el(`<tr><td><a href="#/profile/${uid}">${esc(u.username)}</a></td>
      <td>${(u.roles || []).map(r => `<span class="tag">${esc(r)}</span>`).join(' ') || '<span class="muted">—</span>'}</td>
      <td><div class="row">
        <select data-role><option>DEVELOPER</option><option>SUPPORT</option><option>ADMIN</option></select>
        <button class="btn sm" data-grant>Grant</button></div></td></tr>`);
    tr.querySelector('[data-grant]').onclick = async () => {
      try { await api(`/identity/users/${uid}/roles`, { method: 'POST', body: { role: tr.querySelector('[data-role]').value } });
        toast('Role granted'); render(); } catch (e) { toast(e.message, 'err'); }
    };
    ut.appendChild(tr);
  }

  $('#gc', v).onclick = () => modal({ title: 'Generate gift cards', confirm: 'Generate',
    body: `<div class="field"><label>Value each</label><input id="ga" type="number" min="1" step="0.01" value="25" /></div>
           <div class="field"><label>How many</label><input id="gn" type="number" min="1" max="20" value="3" /></div>`,
    onConfirm: async (m) => {
      const r = await api('/wallet/giftcards', { method: 'POST', idem: true,
        body: { amountMinor: Math.round(parseFloat($('#ga', m).value) * 100), count: parseInt($('#gn', m).value, 10) } });
      modal({ title: 'Gift card codes', confirm: 'Done', onConfirm: () => {},
        body: `<p class="sub">Share these codes — each works once.</p>
               ${(r.codes || []).map(c => `<div class="mono" style="padding:6px 0">${esc(c)}</div>`).join('')}` });
    } });

  $('#fest', v).onclick = () => modal({ title: 'Create a festival', confirm: 'Create',
    body: `<div class="field"><label>Name</label><input id="fn" value="Summer Sale" /></div>
      <div class="field"><label>Description</label><input id="fd" value="Seasonal discounts" /></div>
      <div class="field"><label>Starts</label><input id="fs" type="datetime-local" /></div>
      <div class="field"><label>Ends</label><input id="fe" type="datetime-local" /></div>
      <p class="hint">Add games afterwards; each developer must approve their own discount.</p>`,
    onConfirm: async (m) => {
      const s = $('#fs', m).value ? new Date($('#fs', m).value) : new Date(Date.now() - 60000);
      const e = $('#fe', m).value ? new Date($('#fe', m).value) : new Date(Date.now() + 7 * 864e5);
      const f = await api('/festival/festivals', { method: 'POST', body: { name: $('#fn', m).value,
        description: $('#fd', m).value, startsAt: s.toISOString(), endsAt: e.toISOString() } });
      toast('Festival created');
      const games = (await api('/catalog/games?state=Published&size=50', { auth: false })).items || [];
      modal({ title: 'Add a game to the festival', confirm: 'Add',
        body: `<div class="field"><label>Game</label><select id="fg">${games.map(g => `<option value="${g.gameId}">${esc(g.title)}</option>`).join('')}</select></div>
          <div class="field"><label>Discount %</label><input id="fp" type="number" min="0" max="100" value="30" /></div>`,
        onConfirm: async (m2) => {
          const fid = f.festivalId || f.id;
          await api(`/festival/festivals/${fid}/entries`, { method: 'POST',
            body: { gameId: $('#fg', m2).value, discountPercent: parseInt($('#fp', m2).value, 10) } });
          await api(`/festival/internal/festivals/${fid}/activate`, { method: 'POST' }).catch(() => {});
          toast('Game added — the developer must approve it');
        } });
    } });
  return v;
};

/* ---------- router ---------- */
/* Routes marked `full` render edge-to-edge with no app chrome, and lock body
   scrolling where the design is meant to fit the viewport. */
const ROUTES = [
  [/^#\/$/, V.landing, { full: true, public: true }],
  [/^#\/login$/, () => V.auth('login'), { full: true, public: true, lock: true }],
  [/^#\/signup$/, () => V.auth('signup'), { full: true, public: true, lock: true }],
  [/^#\/store$/, V.store],
  [/^#\/game\/(.+)$/, V.game],
  [/^#\/library$/, V.library],
  [/^#\/wallet$/, V.wallet],
  [/^#\/profile\/?(.*)$/, V.profile],
  [/^#\/forum\/(.+)$/, V.forum],
  [/^#\/market$/, V.market],
  [/^#\/festivals$/, V.festivals],
  [/^#\/achievements$/, V.achievements],
  [/^#\/notifications$/, V.notifications],
  [/^#\/developer$/, V.developer],
  [/^#\/support$/, V.support],
  [/^#\/admin$/, V.admin],
];

async function render() {
  const hash = location.hash || (S.user ? '#/store' : '#/');

  const entry = ROUTES.find(([re]) => re.test(hash));
  const opts = entry?.[2] || {};

  // Signed-in users never see the landing or auth pages; signed-out users are sent
  // to the landing page, not straight at a bare login form.
  if (!S.user && !opts.public) { location.hash = '#/'; return; }
  if (S.user && opts.public) { location.hash = '#/store'; return; }

  const view = $('#view');
  $('#topbar').hidden = !!opts.full || !S.user;
  view.classList.toggle('full', !!opts.full);
  document.body.classList.toggle('locked', !!opts.lock);

  if (S.user && !opts.full) renderChrome();

  if (!entry) {
    view.innerHTML = `<div class="empty"><div class="big">🧭</div>Page not found.
      <a href="${S.user ? '#/store' : '#/'}" style="color:var(--accent-ink)">Go back</a>.</div>`;
    return;
  }

  const [re, fn] = entry;
  const params = hash.match(re).slice(1);
  view.innerHTML = opts.full ? '' : '<div class="card skeleton" style="height:200px"></div>';
  try {
    const node = await fn(...params);
    view.innerHTML = '';
    view.appendChild(node);
    window.scrollTo(0, 0);
  } catch (e) {
    view.innerHTML = `<div class="empty"><div class="big">⚠️</div><p>${esc(e.message)}</p>
      <button class="btn" onclick="location.reload()">Retry</button></div>`;
  }
}

/* ---------- boot ---------- */
window.addEventListener('hashchange', render);
$('#notif-btn').onclick = () => { location.hash = '#/notifications'; };
$('#theme-btn').onclick = toggleTheme;
const savedTheme = localStorage.getItem('laeb.theme');
if (savedTheme) document.documentElement.setAttribute('data-theme', savedTheme);
if (S.token) startHeartbeat();
setInterval(refreshNotifCount, 20000);
render();

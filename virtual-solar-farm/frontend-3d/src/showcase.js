// Runtime for the showcase scenes: layers, personas, console panel, labels, camera.
import { THREE, V3, $, esc, ease, sparkSVG, createPeople } from './core.js';

export function runShowcase(world, cfg) {
  const { camera, controls, composer, renderer, roof } = world;
  /* brand */
  $('bLogo').textContent = cfg.brand.logo; $('bLogo').style.background = cfg.brand.color;
  $('bTitle').textContent = cfg.brand.title; $('bSub').textContent = cfg.brand.sub;
  $('pFoot').textContent = cfg.footnote;

  /* people */
  let current = null, hoverId = null;
  const { people, update: updatePeople } = createPeople(world, cfg.people, (o) => { if (o.persona) select(o.persona); });
  const byPersona = (id) => people.find((o) => o.persona === id);

  /* labels */
  const labels = cfg.labels.map((l) => {
    const el = document.createElement('div'); el.className = 'site' + (l.warn ? ' warn' : ''); el.textContent = l.text;
    $('overlay').appendChild(el); return { ...l, el, p: new V3(...l.p) };
  });

  /* layers */
  let mode = 'both', roofY = cfg.roofOpenY, roofTarget = cfg.roofOpenY;
  roof.position.y = roofY;
  function setLayer(m, moveCam = true) {
    mode = m;
    roofTarget = m === 'roof' ? cfg.roofClosedY : m === 'both' ? cfg.roofOpenY : cfg.roofOpenY + 40;
    if (m !== 'floor') roof.visible = true;
    document.querySelectorAll('[data-layer]').forEach((b) => b.setAttribute('aria-pressed', b.dataset.layer === m ? 'true' : 'false'));
    if (moveCam) flyTo(cfg.cams[m]);
    if (cfg.onLayer) cfg.onLayer(m);
  }
  document.querySelectorAll('[data-layer]').forEach((b) => b.addEventListener('click', () => setLayer(b.dataset.layer)));

  /* camera */
  let fly = null;
  function flyTo(c) {
    const from = { t: controls.target.clone(), s: new THREE.Spherical().setFromVector3(camera.position.clone().sub(controls.target)) };
    fly = { k: 0, from, to: { t: new V3(...c.t), s: new THREE.Spherical(c.r, THREE.MathUtils.degToRad(c.phi), THREE.MathUtils.degToRad(c.theta)) } };
  }
  function angLerp(a, b, k) { let d = b - a; while (d > Math.PI) d -= Math.PI * 2; while (d < -Math.PI) d += Math.PI * 2; return a + d * k; }
  function updateFly(rdt) {
    if (!fly) return;
    fly.k = Math.min(1, fly.k + rdt / 1.6); const k = ease(fly.k);
    controls.target.lerpVectors(fly.from.t, fly.to.t, k);
    const s = new THREE.Spherical(fly.from.s.radius + (fly.to.s.radius - fly.from.s.radius) * k, fly.from.s.phi + (fly.to.s.phi - fly.from.s.phi) * k, angLerp(fly.from.s.theta, fly.to.s.theta, k));
    camera.position.setFromSpherical(s).add(controls.target);
    if (fly.k >= 1) fly = null;
  }
  controls.addEventListener('start', () => { fly = null; });

  /* personas */
  const chips = $('chips');
  for (const p of cfg.personas) {
    const b = document.createElement('button'); b.type = 'button'; b.className = 'chip'; b.dataset.p = p.id;
    b.style.setProperty('--pc', p.color); b.setAttribute('aria-pressed', 'false');
    b.innerHTML = `<i></i><span>${esc(p.short || p.role)}</span>`; b.title = `${p.name}, ${p.role}`;
    b.addEventListener('click', () => select(p.id)); chips.appendChild(b);
  }
  const state = {};
  function render() {
    const p = current; const panel = $('panel');
    panel.style.setProperty('--pc', p.color);
    $('pAv').textContent = p.name[0]; $('pName').textContent = p.name; $('pRole').textContent = p.role;
    let h = `<p class="greet">${esc(p.greet)}</p><div class="tiles">`;
    for (const t of p.tiles) h += `<div class="tile" data-tone="${t.tone || ''}"><div class="l">${esc(t.l)}</div><div class="v num">${esc(t.v)}<small>${esc(t.u || '')}</small></div>${t.d ? `<div class="d">${esc(t.d)}</div>` : ''}</div>`;
    h += '</div>';
    if (p.path) {
      h += `<div class="box"><h3>${esc(p.path.title)}</h3><ul class="path">`;
      for (const r of p.path.rows) h += `<li><span>${esc(r[0])}</span><b class="${r[2] || ''}">${esc(r[1])}</b></li>`;
      h += '</ul></div>';
    }
    if (p.chart) h += `<div class="box"><h3>${esc(p.chart.title)}<span>${p.chart.series.map((s) => `<em style="--sc:${s.color}">${esc(s.name)}</em>`).join('')}</span></h3>${sparkSVG(p.chart)}</div>`;
    h += `<h3 class="sec">${esc(p.feedTitle || 'From your AI operations team')}</h3><ul class="feed">`;
    p.feed.forEach((f, i) => {
      const done = state[p.id + i];
      h += `<li style="--fc:${f.color}"><div class="who"><b>${esc(f.who)}</b>${esc(f.role || '')}</div><p>${esc(done && f.doneText ? f.doneText : f.text)}</p>`;
      if (f.actions) h += `<div class="act">${f.actions.map((a, j) => `<button class="btn ${a.primary ? 'pri' : ''}" data-f="${i}" data-a="${j}" type="button" ${done ? 'disabled' : ''}>${esc(done && a.primary ? a.doneLabel || 'Done' : a.label)}</button>`).join('')}</div>`;
      h += '</li>';
    });
    h += '</ul>';
    $('pBody').innerHTML = h;
    $('pBody').querySelectorAll('.btn[data-f]').forEach((b) => b.addEventListener('click', () => {
      const f = p.feed[+b.dataset.f], a = f.actions[+b.dataset.a];
      if (a.primary) { state[p.id + b.dataset.f] = true; toast(a.toast || 'Done'); if (cfg.onAction) cfg.onAction(p.id, a); render(); }
      else toast(a.toast || 'Opened (showcase only)');
    }));
  }
  function select(id) {
    current = cfg.personas.find((p) => p.id === id);
    document.querySelectorAll('.chip').forEach((c) => c.setAttribute('aria-pressed', c.dataset.p === id ? 'true' : 'false'));
    for (const o of people) if (o.tagEl) { const n = o.tagEl.querySelector('.name'); n.style.setProperty('--pc', o.color); n.setAttribute('aria-current', o.persona === id ? 'true' : 'false'); }
    $('panel').classList.remove('closed'); $('openPanel').hidden = true;
    render(); setLayer(current.view, false); flyTo(current.cam);
    if (cfg.onPersona) cfg.onPersona(id);
  }
  $('pClose').addEventListener('click', () => { $('panel').classList.add('closed'); $('openPanel').hidden = false; });
  $('openPanel').addEventListener('click', () => { $('panel').classList.remove('closed'); $('openPanel').hidden = true; });
  function toast(t) {
    const el = document.createElement('div'); el.className = 'toast'; el.textContent = t; $('toasts').appendChild(el);
    setTimeout(() => el.classList.add('out'), 3600); setTimeout(() => el.remove(), 4100);
  }

  /* picking */
  const ray = new THREE.Raycaster(), ndc = new THREE.Vector2(); let down = null;
  const hits = people.filter((o) => o.persona).map((o) => o.hit);
  function pick(e) { const r = renderer.domElement.getBoundingClientRect(); ndc.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1); ray.setFromCamera(ndc, camera); const h = ray.intersectObjects(hits, false)[0]; return h ? people.find((o) => o.id === h.object.userData.person) : null; }
  renderer.domElement.addEventListener('pointerdown', (e) => { down = [e.clientX, e.clientY]; });
  renderer.domElement.addEventListener('pointerup', (e) => { if (!down || Math.hypot(e.clientX - down[0], e.clientY - down[1]) > 5) return; const o = pick(e); if (o) select(o.persona); });
  renderer.domElement.addEventListener('pointermove', (e) => { const o = mode === 'roof' ? null : pick(e); hoverId = o ? o.id : null; renderer.domElement.style.cursor = o ? 'pointer' : ''; });

  /* frame */
  const proj = new V3(), tmp = new V3();
  function place(el, p, dy = 0) {
    proj.copy(p).project(camera);
    if (proj.z > 1 || Math.abs(proj.x) > 1.2 || Math.abs(proj.y) > 1.2) { el.style.visibility = 'hidden'; return; }
    el.style.visibility = '';
    el._x = (proj.x * 0.5 + 0.5) * window.innerWidth; el._y = (-proj.y * 0.5 + 0.5) * window.innerHeight + dy; el._w = el.offsetWidth; el._h = el.offsetHeight;
    el.style.transform = `translate(${el._x.toFixed(1)}px, ${el._y.toFixed(1)}px) translate(-50%, -100%)`;
  }
  function declutter(els) {
    const v = els.filter((e) => e.style.visibility !== 'hidden' && !e.classList.contains('dim')).sort((p, q) => q._y - p._y);
    for (let i = 0; i < v.length; i++) for (let j = 0; j < i; j++) {
      const a = v[i], b = v[j];
      if (Math.abs(a._x - b._x) < (a._w + b._w) / 2 + 4 && a._y > b._y - b._h - 3 && a._y - a._h < b._y) { a._y = b._y - b._h - 5; a.style.transform = `translate(${a._x.toFixed(1)}px, ${a._y.toFixed(1)}px) translate(-50%, -100%)`; }
    }
  }
  let viewOff = 0;
  let last = performance.now(), realT = 0, frames = 0, slowT = 0, tuned = false;
  function frame() {
    const now = performance.now(); const rdt = Math.min((now - last) / 1000, 0.05); last = now; realT += rdt;
    roofY += (roofTarget - roofY) * (1 - Math.exp(-rdt * 3.2)); roof.position.y = roofY;
    if (mode === 'floor' && Math.abs(roofY - roofTarget) < 0.5) roof.visible = false;
    updatePeople(rdt, current ? (byPersona(current.id) || {}).id : null, hoverId, realT);
    if (cfg.update) cfg.update(rdt, realT, mode);
    updateFly(rdt); controls.update();
    { const pn = $('panel'); const want = !pn.classList.contains('closed') && window.innerWidth > 760 ? Math.min(210, pn.offsetWidth / 2 + 10) : 0;
      viewOff += (want - viewOff) * (1 - Math.exp(-rdt * 6)); const w = window.innerWidth, h = window.innerHeight;
      if (viewOff > 0.5) camera.setViewOffset(w, h, viewOff, 0, w, h); else if (camera.view) camera.clearViewOffset(); }
    composer.render(rdt);
    if (!tuned) { frames++; if (frames > 30) slowT += rdt; if (frames === 150) { tuned = true; const avg = slowT / 120; if (avg > 0.03) world.gtao.enabled = false; if (avg > 0.045) world.setPR(1); } }
    const roofShut = roofY < cfg.roofClosedY + 2;
    for (const o of people) if (o.tagEl) { if (roofShut && roof.visible) o.tagEl.style.visibility = 'hidden'; else place(o.tagEl, tmp.copy(o.root.position).add(new V3(0, 2.35, 0))); }
    for (const l of labels) {
      const onRoof = l.layer === 'roof';
      const hide = (onRoof && (!roof.visible || mode === 'floor')) || (l.layer === 'floor' && roofShut && roof.visible);
      l.el.classList.toggle('dim', hide);
      place(l.el, onRoof ? tmp.copy(l.p).add(new V3(0, roofY, 0)) : l.p);
    }
    declutter([...people.filter((o) => o.tagEl).map((o) => o.tagEl), ...labels.map((l) => l.el)]);
    requestAnimationFrame(frame);
  }
  window.addEventListener('resize', () => {
    camera.aspect = window.innerWidth / window.innerHeight; camera.updateProjectionMatrix();
    renderer.setSize(window.innerWidth, window.innerHeight); composer.setSize(window.innerWidth, window.innerHeight);
  });

  /* start: wide shot, then the first persona */
  const c0 = cfg.cams.intro || cfg.cams.both;
  controls.target.set(...c0.t); camera.position.setFromSpherical(new THREE.Spherical(c0.r, THREE.MathUtils.degToRad(c0.phi), THREE.MathUtils.degToRad(c0.theta))).add(controls.target);
  frame();
  setTimeout(() => select(cfg.personas[0].id), 600);
  window.__sc = { select, setLayer, people, get mode() { return mode; } };
  return { toast, select, setLayer };
}

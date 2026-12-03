// Shared engine for the "千人千面" showcase scenes (data centre, factory).
// A scene module builds its geometry into world.floor / world.roof and passes a config
// with personas, labels and camera presets; this file does rendering, people, layers and UI.
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { Sky } from 'three/addons/objects/Sky.js';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { GTAOPass } from 'three/addons/postprocessing/GTAOPass.js';
import { ShaderPass } from 'three/addons/postprocessing/ShaderPass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { clone as cloneSkinned } from 'three/addons/utils/SkeletonUtils.js';

export { THREE };
export const V3 = THREE.Vector3;
export const $ = (id) => document.getElementById(id);
export const ease = (k) => (k < 0.5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2);
let seed = 11;
export const rnd = () => { seed = (seed * 16807) % 2147483647; return (seed - 1) / 2147483646; };
export const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
export const std = (color, o = {}) => new THREE.MeshStandardMaterial({ color, roughness: 0.85, metalness: 0, ...o });
export function mesh(geo, mat, x = 0, y = 0, z = 0, parent, cast = true) {
  const m = new THREE.Mesh(geo, mat);
  m.position.set(x, y, z); m.castShadow = cast; m.receiveShadow = true;
  parent.add(m); return m;
}
export function box(parent, w, h, d, mat, x, y, z, cast = true) { return mesh(new THREE.BoxGeometry(w, h, d), mat, x, y + h / 2, z, parent, cast); }
export function canvasTex(w, h, draw, srgb = true) {
  const c = document.createElement('canvas'); c.width = w; c.height = h;
  draw(c.getContext('2d'), w, h);
  const t = new THREE.CanvasTexture(c); if (srgb) t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 8;
  return t;
}

/* PV module texture (same look as the solar farm) */
export const panelTex = canvasTex(300, 504, (g, W, Hh) => {
  g.fillStyle = '#2b3038'; g.fillRect(0, 0, W, Hh);
  const cw = (W - 14) / 6, ch = (Hh - 22) / 10;
  for (let i = 0; i < 6; i++) for (let j = 0; j < 10; j++) {
    const x = 7 + i * cw + 1.2, y = 11 + j * ch + 1.2, w = cw - 2.4, h = ch - 2.4, k = 5;
    const v = 0.9 + rnd() * 0.1;
    g.fillStyle = `rgb(${Math.round(132 * v)},${Math.round(150 * v)},${Math.round(188 * v)})`;
    g.beginPath(); g.moveTo(x + k, y); g.lineTo(x + w - k, y); g.lineTo(x + w, y + k); g.lineTo(x + w, y + h - k); g.lineTo(x + w - k, y + h); g.lineTo(x + k, y + h); g.lineTo(x, y + h - k); g.lineTo(x, y + k); g.closePath(); g.fill();
    g.strokeStyle = 'rgba(235,240,248,0.7)'; g.lineWidth = 0.9;
    for (let b = 1; b <= 9; b++) { const bx = x + (w * b) / 10; g.beginPath(); g.moveTo(bx, y); g.lineTo(bx, y + h); g.stroke(); }
  }
});
export const CLEAN = new THREE.Color('#1a2640');
export const DUST = new THREE.Color('#d9bf8a');

/* Rows of tilted modules as two instanced meshes. rows: [{x0, z, n}] ; returns {panels, setTint(i,color)} */
export function pvArray(parent, rows, { y = 0.6, tilt = 0.17, pw = 1.1, pd = 2.2, gap = 0.04 } = {}) {
  let count = 0; for (const r of rows) count += r.n;
  const panels = new THREE.InstancedMesh(new THREE.BoxGeometry(pw, 0.04, pd),
    new THREE.MeshPhysicalMaterial({ map: panelTex, roughness: 0.28, metalness: 0.1, clearcoat: 1, clearcoatRoughness: 0.05, envMapIntensity: 4 }), count);
  const frames = new THREE.InstancedMesh(new THREE.BoxGeometry(pw + 0.05, 0.035, pd + 0.06), std('#c9ced6', { metalness: 0.85, roughness: 0.3 }), count);
  const legs = new THREE.InstancedMesh(new THREE.BoxGeometry(0.06, 1, 0.06), std('#9aa1aa', { metalness: 0.7, roughness: 0.4 }), count * 2);
  const m4 = new THREE.Matrix4(), q = new THREE.Quaternion().setFromEuler(new THREE.Euler(tilt, 0, 0)), s1 = new V3(1, 1, 1);
  let i = 0, li = 0; const index = [];
  for (const r of rows) {
    for (let k = 0; k < r.n; k++) {
      const x = r.x0 + k * (pw + gap);
      m4.compose(new V3(x, y, r.z), q, s1);
      panels.setMatrixAt(i, m4); frames.setMatrixAt(i, m4.clone().multiply(new THREE.Matrix4().makeTranslation(0, -0.03, 0)));
      panels.setColorAt(i, CLEAN);
      const hf = Math.sin(tilt) * pd / 2;
      for (const [dz, h] of [[-pd / 2 + 0.25, y + hf * 0.8], [pd / 2 - 0.25, y - hf * 0.8]]) {
        m4.compose(new V3(x, h / 2, r.z + dz * Math.cos(tilt)), new THREE.Quaternion(), new V3(1, h, 1));
        legs.setMatrixAt(li++, m4);
      }
      index.push({ i, x, z: r.z, row: r }); i++;
    }
  }
  for (const m of [panels, frames, legs]) { m.castShadow = true; m.receiveShadow = true; parent.add(m); }
  panels.instanceColor.needsUpdate = true;
  return { panels, index, tint(i, c) { panels.setColorAt(i, c); panels.instanceColor.needsUpdate = true; } };
}

/* ---------------------------------------------------------------- world */
export function createWorld(cfg) {
  const host = $('scene');
  let renderer;
  try { renderer = new THREE.WebGLRenderer({ antialias: true }); } catch (e) { $('nogl').hidden = false; throw e; }
  let PR = Math.min(window.devicePixelRatio, 1.75);
  renderer.setPixelRatio(PR); renderer.setSize(window.innerWidth, window.innerHeight);
  renderer.shadowMap.enabled = true; renderer.shadowMap.type = THREE.PCFShadowMap;
  renderer.toneMapping = THREE.ACESFilmicToneMapping; renderer.toneMappingExposure = 0.74;
  host.appendChild(renderer.domElement);

  const scene = new THREE.Scene();
  const SUN_DIR = new V3().setFromSphericalCoords(1, THREE.MathUtils.degToRad(cfg.sunPolar ?? 34), THREE.MathUtils.degToRad(cfg.sunAz ?? 60));
  const sky = new Sky(); sky.scale.setScalar(1500);
  Object.assign(sky.material.uniforms, {});
  sky.material.uniforms.turbidity.value = 7; sky.material.uniforms.rayleigh.value = 1.6;
  sky.material.uniforms.mieCoefficient.value = 0.005; sky.material.uniforms.mieDirectionalG.value = 0.85;
  sky.material.uniforms.sunPosition.value.copy(SUN_DIR);
  scene.add(sky);
  scene.fog = new THREE.FogExp2(0xb9c6cf, 0.0021);
  const pmrem = new THREE.PMREMGenerator(renderer);
  { const es = new THREE.Scene(); es.add(sky.clone()); const g = new THREE.Mesh(new THREE.CircleGeometry(400, 32), new THREE.MeshBasicMaterial({ color: 0x6b7f58 })); g.rotation.x = -Math.PI / 2; g.position.y = -2; es.add(g); scene.environment = pmrem.fromScene(es, 0.02).texture; }
  scene.environmentIntensity = 0.28;

  const camera = new THREE.PerspectiveCamera(34, window.innerWidth / window.innerHeight, 0.3, 2000);
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true; controls.dampingFactor = 0.08; controls.minDistance = 6; controls.maxDistance = 220; controls.maxPolarAngle = 1.42;

  scene.add(new THREE.HemisphereLight(0xc7d8ea, 0x4a4a3c, 0.55));
  const sun = new THREE.DirectionalLight(0xfff0dc, 3.2);
  sun.position.copy(SUN_DIR).multiplyScalar(160); sun.castShadow = true;
  sun.shadow.mapSize.set(4096, 4096);
  const S = cfg.shadowSize ?? 70;
  Object.assign(sun.shadow.camera, { left: -S, right: S, top: S, bottom: -S, near: 10, far: 400 });
  sun.shadow.bias = -0.0004; sun.shadow.normalBias = 0.03;
  scene.add(sun);

  const floor = new THREE.Group(); const roof = new THREE.Group(); const site = new THREE.Group();
  scene.add(site, floor, roof);

  const composer = new EffectComposer(renderer, new THREE.WebGLRenderTarget(1, 1, { type: THREE.HalfFloatType, samples: 4 }));
  composer.setPixelRatio(PR); composer.setSize(window.innerWidth, window.innerHeight);
  composer.addPass(new RenderPass(scene, camera));
  const gtao = new GTAOPass(scene, camera, window.innerWidth, window.innerHeight);
  gtao.blendIntensity = 0.8; gtao.updateGtaoMaterial({ radius: 0.9, distanceExponent: 1.3, thickness: 1.0, scale: 1, samples: 16 });
  composer.addPass(gtao);
  composer.addPass(new OutputPass());
  const vignette = new ShaderPass({
    uniforms: { tDiffuse: { value: null } },
    vertexShader: 'varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }',
    fragmentShader: `uniform sampler2D tDiffuse; varying vec2 vUv;
      void main(){ vec2 d = vUv - 0.5; vec4 c = texture2D(tDiffuse, vUv); float v = smoothstep(0.85, 0.25, length(d * vec2(1.0, 1.15)));
        c.rgb *= mix(0.84, 1.0, v); c.rgb = (c.rgb - 0.5) * 1.05 + 0.5; gl_FragColor = c; }`,
  });
  composer.addPass(vignette);

  return { renderer, scene, camera, controls, sun, floor, roof, site, composer, gtao, getPR: () => PR, setPR(p) { PR = p; renderer.setPixelRatio(p); composer.setPixelRatio(p); composer.setSize(window.innerWidth, window.innerHeight); } };
}

/* ---------------------------------------------------------------- people */
export function createPeople(world, list, onPick) {
  const people = list.map((p) => {
    const root = new THREE.Group();
    root.position.set(p.pos[0], p.floorY ?? 0.4, p.pos[1]); root.rotation.y = p.yaw || 0;
    const blob = new THREE.Mesh(new THREE.CircleGeometry(0.55, 24), new THREE.MeshBasicMaterial({ color: 0x000000, transparent: true, opacity: 0.25, depthWrite: false }));
    blob.rotation.x = -Math.PI / 2; blob.position.y = 0.02; root.add(blob);
    const ring = new THREE.Mesh(new THREE.RingGeometry(0.7, 0.8, 48), new THREE.MeshBasicMaterial({ color: p.color, transparent: true, opacity: 0, depthWrite: false }));
    ring.rotation.x = -Math.PI / 2; ring.position.y = 0.03; root.add(ring);
    const hit = new THREE.Mesh(new THREE.CylinderGeometry(0.7, 0.7, 2.6, 10), new THREE.MeshBasicMaterial({ colorWrite: false, depthWrite: false }));
    hit.position.y = 1.3; hit.userData.person = p.id; root.add(hit);
    world.floor.add(root);
    const o = { ...p, root, ring, hit, path: p.loop ? p.loop.map((q) => new V3(q[0], root.position.y, q[1])) : null, seg: 0, pause: rnd() * 2, yawNow: p.yaw || 0, yawWant: p.yaw || 0, w: 0, model: null };
    if (p.tag !== false) {
      const el = document.createElement('div'); el.className = 'tag';
      el.innerHTML = `<button type="button" class="name" aria-label="View as ${esc(p.name)}, ${esc(p.role)}"><span class="dot" style="background:${p.color}"></span><span class="nm">${esc(p.name)}</span><span class="rl">${esc(p.role)}</span></button>`;
      $('overlay').appendChild(el);
      el.querySelector('button').addEventListener('click', () => onPick(o));
      o.tagEl = el;
    }
    return o;
  });
  // skinned model
  if (window.__XBOT_B64) {
    try {
      const bin = atob(window.__XBOT_B64); const buf = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) buf[i] = bin.charCodeAt(i);
      new GLTFLoader().parse(buf.buffer, '', (gltf) => {
        for (const o of people) {
          const m = cloneSkinned(gltf.scene); m.updateMatrixWorld(true);
          const b3 = new THREE.Box3().setFromObject(m); const s = (o.height || 1.75) / Math.max(0.01, b3.max.y - b3.min.y);
          m.scale.setScalar(s); m.position.y = -b3.min.y * s;
          m.traverse((x) => {
            if (!x.isMesh) return;
            x.castShadow = true; x.receiveShadow = true; x.frustumCulled = false; x.material = x.material.clone();
            if (/joint/i.test(x.material.name)) { x.material.color.set(o.joint || o.color); x.material.metalness = 0.4; x.material.roughness = 0.35; }
            else { x.material.color.set(o.body || '#e7e9ee'); x.material.metalness = 0.15; x.material.roughness = 0.4; }
            x.userData.person = o.id;
          });
          o.root.add(m);
          const mixer = new THREE.AnimationMixer(m); const clip = (n) => gltf.animations.find((c) => c.name === n);
          const idle = mixer.clipAction(clip('idle')), walk = mixer.clipAction(clip('walk'));
          idle.play(); walk.play(); walk.setEffectiveWeight(0); idle.time = rnd() * 3;
          o.model = { mixer, idle, walk };
        }
      }, (e) => console.error(e));
    } catch (e) { console.error(e); }
  }
  const tmp = new V3();
  function update(dt, selectedId, hoverId, realT) {
    for (const o of people) {
      let walking = false;
      if (o.path && o.path.length) {
        if (o.pause > 0) o.pause -= dt;
        else {
          const t = o.path[o.seg]; tmp.subVectors(t, o.root.position); tmp.y = 0;
          const d = tmp.length(), step = (o.speed || 1.3) * dt; walking = true;
          if (d > 0.001) o.yawWant = Math.atan2(tmp.x, tmp.z);
          if (d <= step) { o.root.position.copy(t); o.seg = (o.seg + 1) % o.path.length; if (o.stops && o.stops.includes(o.seg)) o.pause = 2 + rnd() * 3; }
          else o.root.position.addScaledVector(tmp.normalize(), step);
        }
      }
      let a = o.yawWant - o.yawNow; while (a > Math.PI) a -= Math.PI * 2; while (a < -Math.PI) a += Math.PI * 2;
      o.yawNow += a * (1 - Math.exp(-dt * 8)); o.root.rotation.y = o.yawNow;
      if (o.model) {
        o.w += ((walking ? 1 : 0) - o.w) * (1 - Math.exp(-dt * 6));
        o.model.walk.setEffectiveWeight(o.w); o.model.idle.setEffectiveWeight(1 - o.w);
        o.model.walk.timeScale = (o.speed || 1.3) / 1.6; o.model.mixer.update(dt);
      }
      const sel = selectedId === o.id, hov = hoverId === o.id;
      o.ring.material.opacity += ((sel ? 0.75 + Math.sin(realT * 4) * 0.2 : hov ? 0.45 : 0) - o.ring.material.opacity) * 0.2;
    }
  }
  return { people, update };
}

/* ---------------------------------------------------------------- UI helpers */
export function sparkSVG(chart) {
  const W = 340, H = 120, pl = 30, pr = 8, pt = 10, pb = 20;
  const all = chart.series.flatMap((s) => s.values);
  const max = chart.max ?? Math.max(...all) * 1.1, min = chart.min ?? 0;
  const n = chart.labels.length;
  const X = (i) => pl + (i * (W - pl - pr)) / (n - 1), Y = (v) => pt + (1 - (v - min) / (max - min)) * (H - pt - pb);
  let s = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(chart.title)}">`;
  for (let k = 0; k <= 2; k++) { const v = min + ((max - min) * k) / 2, y = Y(v); s += `<line x1="${pl}" x2="${W - pr}" y1="${y}" y2="${y}" stroke="rgba(255,255,255,.08)"/><text x="${pl - 5}" y="${y + 3}" text-anchor="end" class="ax">${chart.fmt ? chart.fmt(v) : Math.round(v)}</text>`; }
  chart.labels.forEach((l, i) => { if (l) s += `<text x="${X(i)}" y="${H - 5}" text-anchor="middle" class="ax">${esc(l)}</text>`; });
  for (const se of chart.series) {
    const pts = se.values.map((v, i) => `${X(i).toFixed(1)},${Y(v).toFixed(1)}`).join(' ');
    if (se.area) s += `<polygon points="${X(0)},${Y(min)} ${pts} ${X(se.values.length - 1)},${Y(min)}" fill="${se.color}" opacity=".16"/>`;
    s += `<polyline points="${pts}" fill="none" stroke="${se.color}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>`;
    const li = se.values.length - 1; s += `<circle cx="${X(li)}" cy="${Y(se.values[li])}" r="3" fill="${se.color}"/>`;
  }
  return s + '</svg>';
}

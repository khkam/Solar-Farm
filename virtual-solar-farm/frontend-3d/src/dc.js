// Showcase scene: a data centre with rooftop PV (roof layer) and the data hall, NOC and battery room (work floor).
import { THREE, V3, rnd, std, mesh, box, canvasTex, pvArray, DUST, createWorld } from './core.js';
import { runShowcase } from './showcase.js';

const world = createWorld({ sunPolar: 30, sunAz: 58, shadowSize: 62 });
const { floor, roof, site, scene } = world;
const FY = 0.4;              // top of the floor slab
const WH = 7;                // wall height
const ROOF_CLOSED = FY + WH, ROOF_OPEN = FY + WH + 14;

/* ---------------------------------------------------------------- site */
const groundTex = canvasTex(512, 512, (g, w, h) => {
  g.fillStyle = '#5d7442'; g.fillRect(0, 0, w, h);
  for (let i = 0; i < 9000; i++) { const v = 90 + rnd() * 60; g.fillStyle = `rgba(${v * 0.75},${v},${v * 0.55},0.35)`; g.fillRect(rnd() * w, rnd() * h, 2, 2); }
});
groundTex.wrapS = groundTex.wrapT = THREE.RepeatWrapping; groundTex.repeat.set(40, 40);
mesh(new THREE.PlaneGeometry(600, 600).rotateX(-Math.PI / 2), std('#ffffff', { map: groundTex }), 0, 0, 0, site, false);
const asphalt = std('#3d4248', { roughness: 0.95 });
const concrete = std('#9fa3a5', { roughness: 0.9 });
mesh(new THREE.PlaneGeometry(92, 64).rotateX(-Math.PI / 2), concrete, 6, 0.02, 0, site, false);
mesh(new THREE.PlaneGeometry(150, 12).rotateX(-Math.PI / 2), asphalt, 0, 0.03, 40, site, false);
mesh(new THREE.PlaneGeometry(30, 22).rotateX(-Math.PI / 2), asphalt, -55, 0.03, 24, site, false);
// parking lines
for (let i = 0; i < 10; i++) mesh(new THREE.PlaneGeometry(0.15, 5).rotateX(-Math.PI / 2), std('#e9e6da'), -68 + i * 3, 0.04, 22, site, false);
// generator yard and transformers (outside, east side)
for (let i = 0; i < 3; i++) {
  const gz = -14 + i * 7;
  box(site, 6, 2.9, 2.5, std('#d9d6cc', { roughness: 0.6 }), 42, 0, gz);
  box(site, 0.5, 1.4, 0.5, std('#6c7178', { metalness: 0.6 }), 43.8, 2.9, gz);
}
box(site, 3.2, 2.4, 2.6, std('#7d8a6a'), 42, 0, 9); box(site, 3.2, 2.4, 2.6, std('#7d8a6a'), 42, 0, 13.5);
box(site, 4, 2.2, 2.2, std('#cfcac0'), 38, 0, -24);
// fence
{
  const post = new THREE.InstancedMesh(new THREE.BoxGeometry(0.08, 2.2, 0.08), std('#8b9096', { metalness: 0.6 }), 120); let n = 0; const m4 = new THREE.Matrix4();
  const pts = [[-46, -32], [52, -32], [52, 33], [-46, 33]];
  for (let s = 0; s < 4; s++) { const [a, b] = [pts[s], pts[(s + 1) % 4]]; const L = Math.hypot(b[0] - a[0], b[1] - a[1]); const k = Math.floor(L / 3.6);
    for (let i = 0; i < k && n < 120; i++) { m4.setPosition(a[0] + (b[0] - a[0]) * i / k, 1.1, a[1] + (b[1] - a[1]) * i / k); post.setMatrixAt(n++, m4); }
    const mid = new V3((a[0] + b[0]) / 2, 1.1, (a[1] + b[1]) / 2); const f = mesh(new THREE.PlaneGeometry(L, 2), new THREE.MeshStandardMaterial({ color: 0x9aa0a6, transparent: true, opacity: 0.18, side: THREE.DoubleSide, depthWrite: false }), mid.x, 1.1, mid.z, site, false); f.rotation.y = -Math.atan2(b[1] - a[1], b[0] - a[0]); }
  post.count = n; site.add(post);
}
// trees
{
  const trunk = std('#5a4632'), leaf = std('#3e5a2e', { roughness: 0.9 }), leaf2 = std('#4f6b35', { roughness: 0.9 });
  const spots = []; for (let i = 0; i < 46; i++) { const a = rnd() * Math.PI * 2, r = 64 + rnd() * 60; spots.push([Math.cos(a) * r + 6, Math.sin(a) * r * 0.8]); }
  spots.push([-40, 36], [-30, 36], [-20, 36], [20, 36], [30, 36]);
  for (const [x, z] of spots) { const s = 0.8 + rnd() * 0.7; mesh(new THREE.CylinderGeometry(0.18 * s, 0.25 * s, 2.4 * s, 6), trunk, x, 1.2 * s, z, site); mesh(new THREE.IcosahedronGeometry(2.1 * s, 1), rnd() > 0.5 ? leaf : leaf2, x, 3.4 * s, z, site); }
}

/* ---------------------------------------------------------------- work floor */
box(floor, 64.6, FY, 40.6, std('#7c8084', { roughness: 0.9 }), 0, 0, 0);
const hallTex = canvasTex(256, 256, (g, w, h) => {
  g.fillStyle = '#b4b8bb'; g.fillRect(0, 0, w, h);
  g.strokeStyle = '#8c9196'; g.lineWidth = 3; for (let i = 0; i <= 4; i++) { g.beginPath(); g.moveTo(i * 64, 0); g.lineTo(i * 64, h); g.stroke(); g.beginPath(); g.moveTo(0, i * 64); g.lineTo(w, i * 64); g.stroke(); }
});
hallTex.wrapS = hallTex.wrapT = THREE.RepeatWrapping; hallTex.repeat.set(39.5 / 2.4, 39.5 / 2.4);
mesh(new THREE.PlaneGeometry(39.5, 39.5).rotateX(-Math.PI / 2), std('#ffffff', { map: hallTex, roughness: 0.7 }), -11.8, FY + 0.01, 0, floor, false);
const carpet = canvasTex(128, 128, (g, w, h) => { g.fillStyle = '#2c3442'; g.fillRect(0, 0, w, h); for (let i = 0; i < 3000; i++) { g.fillStyle = `rgba(255,255,255,${rnd() * 0.05})`; g.fillRect(rnd() * w, rnd() * h, 1, 1); } });
carpet.wrapS = carpet.wrapT = THREE.RepeatWrapping; carpet.repeat.set(6, 5);
mesh(new THREE.PlaneGeometry(22.6, 17.8).rotateX(-Math.PI / 2), std('#ffffff', { map: carpet }), 20.6, FY + 0.01, -10.9, floor, false);
mesh(new THREE.PlaneGeometry(22.6, 17.8).rotateX(-Math.PI / 2), std('#a7acaf', { roughness: 0.8 }), 20.6, FY + 0.01, 10.9, floor, false);

// walls: back + left full height, front + right cut away low
const wallMat = std('#cfccc4', { roughness: 0.75 }), capMat = std('#6b7076');
box(floor, 64.6, WH, 0.3, wallMat, 0, FY, -20.15); box(floor, 0.3, WH, 40.6, wallMat, -32.15, FY, 0);
box(floor, 64.6, 1.1, 0.3, wallMat, 0, FY, 20.15); box(floor, 0.3, 1.1, 40.6, wallMat, 32.15, FY, 0);
box(floor, 64.6, 0.06, 0.32, capMat, 0, FY + 1.1, 20.15); box(floor, 0.32, 0.06, 40.6, capMat, 32.15, FY + 1.1, 0);
// glass partitions
const glass = new THREE.MeshPhysicalMaterial({ color: 0xbfd8e6, roughness: 0.05, metalness: 0, transparent: true, opacity: 0.16, depthWrite: false, side: THREE.DoubleSide });
const mull = std('#5c6168', { metalness: 0.6, roughness: 0.4 });
function glassWall(x, z, len, alongX, h = 3.4) {
  const g = mesh(new THREE.PlaneGeometry(len, h), glass, x, FY + h / 2, z, floor, false); if (!alongX) g.rotation.y = Math.PI / 2;
  const n = Math.round(len / 2.4);
  for (let i = 0; i <= n; i++) { const o = -len / 2 + (i * len) / n; box(floor, 0.08, h, 0.08, mull, alongX ? x + o : x, FY, alongX ? z : z + o, false); }
  box(floor, alongX ? len : 0.1, 0.1, alongX ? 0.1 : len, mull, x, FY + h - 0.1, z, false);
}
glassWall(8.95, 0, 40, false, 4.2);
glassWall(20.6, -1.9, 22.6, true); glassWall(20.6, 1.9, 22.6, true);

// racks
const rackFront = canvasTex(64, 256, (g, w, h) => {
  g.fillStyle = '#16191e'; g.fillRect(0, 0, w, h);
  for (let u = 0; u < 21; u++) { const y = 8 + u * 11.6; g.fillStyle = u % 5 === 4 ? '#1d2127' : '#262b33'; g.fillRect(4, y, w - 8, 10); g.fillStyle = '#0d0f12'; for (let k = 0; k < 6; k++) g.fillRect(8 + k * 7, y + 3, 4, 4); }
});
const rackLed = canvasTex(64, 256, (g, w, h) => {
  g.fillStyle = '#000'; g.fillRect(0, 0, w, h);
  for (let u = 0; u < 21; u++) { const y = 8 + u * 11.6; if (u % 5 === 4) continue; g.fillStyle = rnd() > 0.15 ? '#3cff9a' : '#59b8ff'; g.fillRect(w - 14, y + 4, 3, 3); if (rnd() > 0.5) { g.fillStyle = '#59b8ff'; g.fillRect(w - 20, y + 4, 3, 3); } }
});
const rackSide = std('#1f2329', { metalness: 0.5, roughness: 0.45 });
const rackFaceM = new THREE.MeshStandardMaterial({ map: rackFront, emissiveMap: rackLed, emissive: 0xffffff, emissiveIntensity: 1.6, roughness: 0.5, metalness: 0.3 });
const rackMats = [rackSide, rackSide, std('#2a2f36'), rackSide, rackFaceM, rackFaceM];
const AISLES = [-14, -7.6, -1.2, 5.2, 11.6], SEGS = [-28.6, -9.4], PER = 28;
const racks = new THREE.InstancedMesh(new THREE.BoxGeometry(0.6, 2.2, 1.2), rackMats, AISLES.length * 2 * SEGS.length * PER);
{
  const m4 = new THREE.Matrix4(); let n = 0;
  for (const zc of AISLES) for (const side of [-1, 1]) for (const x0 of SEGS) for (let k = 0; k < PER; k++) {
    m4.makeRotationY(side < 0 ? 0 : Math.PI); m4.setPosition(x0 + k * 0.6, FY + 1.1, zc + side * 1.2); racks.setMatrixAt(n++, m4);
  }
  racks.castShadow = true; racks.receiveShadow = true; floor.add(racks);
}
// cold-aisle containment, cable trays, end doors
const contain = new THREE.MeshPhysicalMaterial({ color: 0x9cc8e6, transparent: true, opacity: 0.32, roughness: 0.1, depthWrite: false, side: THREE.DoubleSide });
const tray = std('#e2b53a', { metalness: 0.4, roughness: 0.5 });
for (const zc of AISLES) for (const x0 of SEGS) {
  const len = PER * 0.6, cx = x0 + len / 2 - 0.3;
  mesh(new THREE.PlaneGeometry(len, 1.2).rotateX(-Math.PI / 2), contain, cx, FY + 2.22, zc, floor, false);
  for (const e of [-1, 1]) { const d = mesh(new THREE.PlaneGeometry(1.2, 2.2), contain, cx + e * (len / 2), FY + 1.1, zc, floor, false); d.rotation.y = Math.PI / 2; }
  for (const side of [-1, 1]) box(floor, len, 0.08, 0.35, tray, cx, FY + 2.75, zc + side * 1.2, false);
}
// CRAH units along the left wall
for (let i = 0; i < 6; i++) { const z = -16 + i * 6.4; box(floor, 1.1, 2.4, 2.6, std('#dfe2e4', { roughness: 0.6 }), -30.9, FY, z); box(floor, 0.05, 1.6, 2.2, std('#59606a'), -30.33, FY + 0.4, z, false); }

// NOC: video wall + desks
const wallTex = canvasTex(1024, 264, (g, w, h) => {
  g.fillStyle = '#05080c'; g.fillRect(0, 0, w, h);
  const tiles = [[10, 10, 330, 120, 'Power path · 2N OK', '#3cff9a'], [350, 10, 330, 120, 'IT load 2,740 kW', '#59b8ff'], [690, 10, 324, 120, 'Rooftop PV 226 kW', '#ffc24d'], [10, 140, 500, 114, 'Cooling · PUE 1.42', '#59b8ff'], [520, 140, 494, 114, 'ESS SOC 86% · reserve 40%', '#3cff9a']];
  for (const [x, y, tw, th, t, c] of tiles) {
    g.fillStyle = '#0d141c'; g.fillRect(x, y, tw, th); g.fillStyle = c; g.font = '600 22px Inter, sans-serif'; g.fillText(t, x + 14, y + 32);
    g.strokeStyle = c; g.lineWidth = 2.5; g.beginPath(); for (let i = 0; i <= 30; i++) { const px = x + 14 + (i * (tw - 28)) / 30, py = y + th - 22 - (Math.sin(i * 0.5 + x) * 0.3 + 0.5 + rnd() * 0.15) * (th - 70); i ? g.lineTo(px, py) : g.moveTo(px, py); } g.stroke();
  }
});
const vw = mesh(new THREE.PlaneGeometry(13, 3.35), new THREE.MeshStandardMaterial({ map: wallTex, emissiveMap: wallTex, emissive: 0xffffff, emissiveIntensity: 1.1, roughness: 0.4 }), 20.6, FY + 2.6, -19.95, floor, false);
box(floor, 13.4, 3.7, 0.12, std('#111'), 20.6, FY + 0.75, -20.0, false);
const screenMat = new THREE.MeshStandardMaterial({ color: 0x0b1118, emissive: 0x4fa3ff, emissiveIntensity: 0.55 });
const deskMat = std('#e9e7e1', { roughness: 0.5 }), chairMat = std('#24282e');
for (const dz of [-13.5, -8.6]) for (let i = 0; i < 4; i++) {
  const dx = 13.6 + i * 4.6;
  box(floor, 3.8, 0.06, 1.0, deskMat, dx, FY + 0.74, dz); box(floor, 3.6, 0.72, 0.06, std('#c9c6bf'), dx, FY, dz + 0.45, false);
  for (const o of [-0.7, 0.7]) { const s = mesh(new THREE.BoxGeometry(1.1, 0.62, 0.04), screenMat, dx + o, FY + 1.18, dz - 0.25, floor, false); s.rotation.y = o > 0 ? -0.12 : 0.12; }
  box(floor, 0.6, 0.5, 0.6, chairMat, dx, FY, dz + 1.05);
}
// battery room (ESS) and UPS
const essMat = std('#e8ebee', { roughness: 0.55 }), essLed = new THREE.MeshStandardMaterial({ color: 0x0a1a10, emissive: 0x3cff9a, emissiveIntensity: 1.4 });
const essGroup = new THREE.Group(); floor.add(essGroup);
for (const rz of [8.4, 13.4]) for (let i = 0; i < 9; i++) { const x = 11.8 + i * 2.3; box(essGroup, 2.0, 2.3, 1.1, essMat, x, FY, rz); mesh(new THREE.BoxGeometry(1.6, 0.06, 0.02), essLed, x, FY + 1.9, rz + 0.56, essGroup, false); }
for (let i = 0; i < 8; i++) box(floor, 0.9, 2.0, 1.0, std('#5d646d', { metalness: 0.3 }), 12 + i * 1.0, FY, 4.2);
box(floor, 4.5, 2.0, 1.0, std('#5d646d', { metalness: 0.3 }), 25.5, FY, 4.2);
box(floor, 1.2, 2.2, 0.8, std('#c7442f'), 30.6, FY, 17.8);

/* ---------------------------------------------------------------- roof */
const roofTex = canvasTex(256, 256, (g, w, h) => { g.fillStyle = '#a9aba9'; g.fillRect(0, 0, w, h); for (let i = 0; i < 5000; i++) { const v = 150 + rnd() * 50; g.fillStyle = `rgba(${v},${v},${v - 4},0.4)`; g.fillRect(rnd() * w, rnd() * h, 2, 2); } g.strokeStyle = 'rgba(120,120,120,0.35)'; g.strokeRect(0, 0, w, h); });
roofTex.wrapS = roofTex.wrapT = THREE.RepeatWrapping; roofTex.repeat.set(8, 5);
box(roof, 64.6, 0.5, 40.6, std('#ffffff', { map: roofTex, roughness: 0.95 }), 0, 0, 0);
const parapet = std('#c2c0b9');
box(roof, 64.6, 0.9, 0.3, parapet, 0, 0.5, -20.15); box(roof, 64.6, 0.9, 0.3, parapet, 0, 0.5, 20.15);
box(roof, 0.3, 0.9, 40.6, parapet, -32.15, 0.5, 0); box(roof, 0.3, 0.9, 40.6, parapet, 32.15, 0.5, 0);
// PV: 7 rows x 2 modules deep x 36 = 504 modules (about 292 kWp)
const pvRows = [];
for (const rz of [-15.8, -10.6, -5.4, -0.2, 5.0, 10.2, 15.4]) for (const dz of [-1.13, 1.13]) pvRows.push({ x0: -29.6, z: rz + dz, n: 36 });
const pv = pvArray(roof, pvRows, { y: 1.35, tilt: 0.17 });
// dust on array B (one row block)
const dusty = pv.index.filter((p) => Math.abs(p.z - 10.2) < 1.5 && p.x > -6 && p.x < 8);
const dustCol = new THREE.Color('#1a2640').lerp(DUST, 0.55);
for (const d of dusty) pv.tint(d.i, dustCol);
// chillers with fans
const fans = [];
for (let i = 0; i < 4; i++) {
  const z = -14 + i * 8.6;
  box(roof, 13, 2.4, 3.6, std('#dfe1e3', { roughness: 0.55 }), 23, 0.5, z);
  for (let k = 0; k < 4; k++) {
    const fx = 18.2 + k * 3.2;
    mesh(new THREE.CylinderGeometry(1.25, 1.25, 0.3, 28), std('#4c535b', { metalness: 0.5 }), fx, 3.05, z, roof);
    const b = new THREE.Group(); b.position.set(fx, 3.22, z); roof.add(b);
    for (let j = 0; j < 4; j++) { const bl = mesh(new THREE.BoxGeometry(2.1, 0.03, 0.28), std('#23272c'), 0, 0, 0, b, false); bl.rotation.y = (j * Math.PI) / 4; }
    fans.push(b);
  }
}
// pipes, inverters, hatch
for (const z of [-17.6, 17.6]) mesh(new THREE.CylinderGeometry(0.25, 0.25, 15, 12).rotateZ(Math.PI / 2), std('#5b86a8', { metalness: 0.5, roughness: 0.4 }), 23, 0.95, z, roof);
for (let i = 0; i < 6; i++) box(roof, 0.9, 1.1, 0.4, std('#e9ecef', { roughness: 0.5 }), 13.6, 0.5, -15 + i * 6);
box(roof, 1.6, 1.0, 1.6, std('#8c9298'), 30, 0.5, -18);

/* layer guides: corner lines between the floor and the lifted roof */
const guideMat = new THREE.LineDashedMaterial({ color: 0x9fd6ff, dashSize: 0.6, gapSize: 0.45, transparent: true, opacity: 0.7 });
const guides = [[-32.3, -20.3], [32.3, -20.3], [32.3, 20.3], [-32.3, 20.3]].map(([x, z]) => {
  const g = new THREE.BufferGeometry().setFromPoints([new V3(x, FY + WH, z), new V3(x, FY + WH + 1, z)]);
  const l = new THREE.Line(g, guideMat); scene.add(l); return l;
});

/* highlight frames, shown per persona */
function frameBox(w, h, d, x, y, z, color, parent = floor) {
  const e = new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.BoxGeometry(w, h, d)), new THREE.LineBasicMaterial({ color, transparent: true, opacity: 0 }));
  e.position.set(x, y, z); parent.add(e); return e;
}
const HL = {
  dust: frameBox(15.5, 1.6, 5, 1, 1.4, 10.2, 0xf0a23a, roof),
  chillers: frameBox(14, 3.2, 31, 23, 2, -1.1, 0x2f9ee6, roof),
  noc: frameBox(22.4, 3.6, 17.6, 20.6, FY + 1.8, -10.9, 0x8b6cf0),
  ess: frameBox(22.4, 2.8, 17.6, 20.6, FY + 1.4, 10.9, 0x8b6cf0),
  pv: frameBox(43, 2.2, 36, -9.4, 1.4, -0.2, 0x2fb36b, roof),
};
const SHOW = { facility: ['dust', 'chillers'], noc: ['noc', 'ess'], sustain: ['pv'], finance: ['dust', 'ess'] };
let shown = [];

/* ---------------------------------------------------------------- personas (sample data) */
const C = { facility: '#2f9ee6', noc: '#8b6cf0', sustain: '#2fb36b', finance: '#f0a23a' };
const AI = { pe: ['Wei Jie', ' · AI Platform Engineer', '#1aa3c4'], ops: ['Ravi', ' · AI Field Ops', '#f08a24'], mgr: ['Aisyah', ' · AI Energy Manager', '#7c5ce0'] };
const ai = (k, text, extra = {}) => ({ who: AI[k][0], role: AI[k][1], color: AI[k][2], text, ...extra });
const novDays = (() => { const v = []; for (let i = 0; i < 27; i++) v.push([5, 6, 13, 19, 20, 24].includes(i) ? 0.9 + rnd() * 0.3 : 1.45 + rnd() * 0.4); const s = v.reduce((a, b) => a + b, 0); return v.map((x) => +(x * 41.6 / s).toFixed(2)); })();

const personas = [
  {
    id: 'facility', name: 'Farah Aziz', role: 'Facility Manager', short: 'Facility', color: C.facility, view: 'both',
    cam: { t: [0, 9, 2], r: 108, phi: 56, theta: 30 },
    greet: 'Good morning, Farah. Cooling is the biggest lever today. Rooftop solar is covering about 6% of the load at midday.',
    tiles: [
      { l: 'PUE now', v: '1.42', d: '▼ 0.02 vs last week', tone: 'good' },
      { l: 'Cooling load', v: '1,020', u: 'kW', d: '4 of 4 chillers running' },
      { l: 'Rooftop solar', v: '226', u: 'kW', d: '77% of 292 kWp' },
      { l: 'Open work orders', v: '2', d: '1 waiting on a drone check', tone: 'warn' },
    ],
    chart: { title: 'Rooftop solar today (kW)', labels: ['07', '', '08', '', '09', '', '10', '', '11', '11:30'], series: [
      { name: 'Expected', color: '#7f8a97', values: [10, 40, 86, 132, 170, 200, 220, 232, 238, 241] },
      { name: 'Actual', color: C.facility, area: true, values: [9, 37, 80, 124, 160, 188, 207, 218, 224, 226] }] },
    feed: [
      ai('pe', 'Roof array B (string B-07 and its neighbours) has run 12% under its own baseline since Tuesday. The pattern looks like dust from the road works next door.'),
      ai('ops', 'Drone check booked for 14:00 while it stays dry. If it confirms dust, I will send a cleaning request to Mr Lim.', { actions: [{ label: 'View drone plan', toast: 'Drone plan opened (showcase only)' }] }),
      ai('pe', 'Chiller CH-3 condenser fans draw 9% more power than CH-1 at the same load. Added to Thursday\'s maintenance round.'),
    ],
  },
  {
    id: 'noc', name: 'Jun Hao', role: 'NOC Engineer', short: 'NOC', color: C.noc, view: 'floor',
    cam: { t: [19, 1.5, -4], r: 40, phi: 50, theta: 22 },
    greet: 'Power path is healthy. Rooftop solar is never on the critical path. It only reduces grid import.',
    tiles: [
      { l: 'IT load', v: '2,740', u: 'kW', d: 'PUE 1.42' },
      { l: 'UPS load', v: '46', u: '%', d: '2N, both sides online', tone: 'good' },
      { l: 'Battery ride-through', v: '32', u: 'min', d: 'SOC 86% · 40% held in reserve' },
      { l: 'Grid', v: '11', u: 'kV', d: 'Normal · 50.01 Hz', tone: 'good' },
    ],
    path: { title: 'Power path', rows: [['Utility feeds A / B', 'Online', 'ok'], ['UPS A / UPS B', '46% / 45%', 'ok'], ['Battery storage', 'Peak shaving · reserve held', 'ok'], ['Generators G1–G3', 'Standby · tested 3 days ago', 'ok'], ['Rooftop PV', 'Grid-tied, non-critical', '']] },
    chart: { title: 'UPS load, last 12 h (%)', min: 30, max: 60, labels: ['00', '', '', '03', '', '', '06', '', '', '09', '', '11'], series: [{ name: 'UPS A', color: C.noc, values: [44, 44, 45, 44, 45, 46, 46, 47, 46, 46, 46, 46] }] },
    feed: [
      ai('mgr', 'Storm risk is 70% after 17:00. I will hold the battery reserve at 40% until 21:00 instead of peak shaving down to 20%.', { actions: [{ label: 'Acknowledge', primary: true, doneLabel: 'Acknowledged', toast: 'Reserve plan acknowledged' }] }),
      ai('pe', 'Rooftop array B is low. It does not touch the critical load, and Facilities is handling it.'),
    ],
  },
  {
    id: 'sustain', name: 'Priya Nair', role: 'Sustainability Lead', short: 'Sustainability', color: C.sustain, view: 'roof',
    cam: { t: [-5, 8, 0], r: 78, phi: 44, theta: 26 },
    greet: 'On-site solar is on track for about 46 MWh in November. That is about 1.6% of site energy, so the rest of the target depends on green tariffs and offsite supply.',
    tiles: [
      { l: 'Solar this month', v: '41.6', u: 'MWh', d: '▲ 4% vs October', tone: 'good' },
      { l: 'On-site renewable share', v: '1.6', u: '%', d: 'Of total site energy' },
      { l: 'CO₂e avoided', v: '31', u: 't', d: 'Illustrative grid factor' },
      { l: 'November report', v: 'Draft', d: 'Ready for your review', tone: 'warn' },
    ],
    chart: { title: 'Solar energy per day, November (MWh)', min: 0, max: 2.2, fmt: (v) => v.toFixed(1), labels: novDays.map((_, i) => ([0, 6, 13, 20, 26].includes(i) ? String(i + 1) : '')), series: [{ name: 'Daily', color: C.sustain, area: true, values: novDays }] },
    feed: [
      ai('mgr', 'The November Scope 2 draft is ready: 41.6 MWh of on-site solar to date, with method notes attached.', { actions: [{ label: 'Approve for audit', primary: true, doneLabel: 'Approved', toast: 'Sent to the auditor (showcase only)' }, { label: 'Download draft', toast: 'Download started (showcase only)' }] }),
      ai('pe', 'Dust on array B costs about 95 kWh a day. Cleaning it keeps November on plan.'),
    ],
  },
  {
    id: 'finance', name: 'Lim Wei Ming', role: 'Chief Financial Officer', short: 'Finance', color: C.finance, view: 'both',
    cam: { t: [2, 8, 2], r: 120, phi: 58, theta: 38 },
    greet: 'Rooftop solar has saved about RM 14,600 this month, and the battery about RM 9,600 in demand charges. One approval is waiting for you.',
    tiles: [
      { l: 'Solar savings, Nov', v: 'RM 14.6k', d: 'Illustrative tariff' },
      { l: 'Demand charge avoided', v: 'RM 9.6k', d: 'Battery peak shaving' },
      { l: 'Payback progress', v: '41', u: '%', d: 'Year 2.2 of 5.4' },
      { l: 'Waiting for you', v: '1', d: 'RM 450 cleaning', tone: 'warn' },
    ],
    chart: { title: 'Solar savings per month (RM thousand)', min: 10, max: 17, fmt: (v) => v.toFixed(0), labels: ['Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov'], series: [{ name: 'Savings', color: C.finance, area: true, values: [13.1, 14.2, 14.9, 13.8, 15.1, 14.6] }] },
    feed: [
      ai('ops', 'Request: wash roof array B (8 strings) by contractor, RM 450. Dust costs about RM 33 a day, so it pays back in about two weeks. I will only send the crew if the 14:00 drone check confirms dust.', {
        doneText: 'You approved this at 11:42. Ravi will book the crew if the 14:00 drone check confirms dust.',
        actions: [{ label: 'Approve RM 450', primary: true, doneLabel: 'Approved', toast: 'Approved. Ravi books the crew once the drone confirms dust.' }, { label: 'Ask for details', toast: 'Ravi will answer in this thread (showcase only)' }] }),
      ai('mgr', 'October: solar and battery together cut the electricity bill by 11.8% against the 2024 baseline.'),
    ],
  },
];

runShowcase(world, {
  brand: { logo: 'K7', color: '#1f6feb', title: 'KL-7 Data Centre · Energy Console', sub: 'Delivered by Cahaya Solar (fictional) · sample data' },
  footnote: 'Showcase with sample data. Each role sees its own console on the same platform data; the live demo is the solar farm.',
  personas, roofClosedY: ROOF_CLOSED, roofOpenY: ROOF_OPEN,
  cams: {
    intro: { t: [0, 6, 0], r: 165, phi: 60, theta: 55 },
    both: { t: [0, 9, 2], r: 110, phi: 56, theta: 30 },
    roof: { t: [-3, 8, 0], r: 82, phi: 44, theta: 26 },
    floor: { t: [-2, 1, 1], r: 78, phi: 50, theta: 28 },
  },
  people: [
    { id: 'farah', persona: 'facility', name: 'Farah', role: 'Facility Manager', color: C.facility, body: '#e9eef4', joint: C.facility, pos: [-2, 17.4], yaw: 0, loop: [[-2, 17.4], [-22, 17.4], [-22, 14.6], [-2, 14.6]], stops: [1, 3], speed: 1.1, floorY: FY },
    { id: 'jun', persona: 'noc', name: 'Jun Hao', role: 'NOC Engineer', color: C.noc, body: '#2c3138', joint: C.noc, pos: [16, -11.2], yaw: Math.PI, floorY: FY },
    { id: 'priya', persona: 'sustain', name: 'Priya', role: 'Sustainability', color: C.sustain, body: '#eef3ee', joint: C.sustain, pos: [25.5, -16.4], yaw: -2.6, floorY: FY },
    { id: 'lim', persona: 'finance', name: 'Mr Lim', role: 'CFO', color: C.finance, body: '#3a3f47', joint: C.finance, pos: [22, 0], yaw: -0.9, floorY: FY },
    { id: 'tech1', tag: false, name: 'Technician', role: '', color: '#888', body: '#e3772b', joint: '#2b2e33', pos: [-26, -4.4], loop: [[-26, -4.4], [6, -4.4], [6, 1.9], [-26, 1.9]], stops: [1, 3], speed: 1.2, floorY: FY },
    { id: 'tech2', tag: false, name: 'Technician', role: '', color: '#888', body: '#e3772b', joint: '#2b2e33', pos: [12, 11], loop: [[12, 11], [29, 11], [29, 6.5], [12, 6.5]], stops: [1, 3], speed: 1.0, floorY: FY },
  ],
  labels: [
    { text: 'Data hall · 560 racks', p: [-12, 4.2, -18], layer: 'floor' },
    { text: 'NOC', p: [12, 4.4, -17.5], layer: 'floor' },
    { text: 'UPS & battery room · 2 MWh', p: [20.6, 3.8, 11], layer: 'floor' },
    { text: 'Rooftop PV · 504 modules · 292 kWp', p: [-12, 3.4, -19], layer: 'roof' },
    { text: 'Chillers CH-1 to CH-4', p: [23, 4.6, -18], layer: 'roof' },
    { text: 'Array B · 12% below baseline', p: [1, 3.2, 12.4], layer: 'roof', warn: true },
    { text: 'Generators', p: [42, 4.2, -14], layer: 'site' },
  ],
  onPersona(id) {
    for (const k of shown) HL[k].userData.on = false;
    shown = SHOW[id] || []; for (const k of shown) HL[k].userData.on = true;
  },
  update(dt, t, mode) {
    for (const f of fans) f.rotation.y += dt * 9;
    for (const k in HL) { const m = HL[k].material; const want = HL[k].userData.on ? 0.55 + Math.sin(t * 3.2) * 0.35 : 0; m.opacity += (want - m.opacity) * 0.12; HL[k].visible = m.opacity > 0.02; }
    const top = roof.position.y;
    for (const g of guides) { const p = g.geometry.attributes.position; p.setY(1, top); p.needsUpdate = true; g.computeLineDistances(); g.visible = roof.visible && top > ROOF_CLOSED + 1.5; }
    vw.material.emissiveIntensity = 1.0 + Math.sin(t * 1.3) * 0.08;
  },
});

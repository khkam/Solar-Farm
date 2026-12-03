// Showcase scene: an electronics assembly plant. Roof layer: metal deck covered in PV with roof inverters.
// Work floor: SMT lines with moving boards, assembly benches, warehouse with a forklift, compressor room, office.
import { THREE, V3, rnd, std, mesh, box, canvasTex, pvArray, createWorld } from './core.js';
import { runShowcase } from './showcase.js';

const world = createWorld({ sunPolar: 32, sunAz: 62, shadowSize: 85 });
const { floor, roof, site, scene } = world;
const FY = 0.4, WH = 9;
const ROOF_CLOSED = FY + WH, ROOF_OPEN = FY + WH + 22;
const BW = 90, BD = 50, X0 = -BW / 2, Z0 = -BD / 2;

/* ---------------------------------------------------------------- site */
const groundTex = canvasTex(512, 512, (g, w, h) => {
  g.fillStyle = '#5d7442'; g.fillRect(0, 0, w, h);
  for (let i = 0; i < 9000; i++) { const v = 90 + rnd() * 60; g.fillStyle = `rgba(${v * 0.75},${v},${v * 0.55},0.35)`; g.fillRect(rnd() * w, rnd() * h, 2, 2); }
});
groundTex.wrapS = groundTex.wrapT = THREE.RepeatWrapping; groundTex.repeat.set(40, 40);
mesh(new THREE.PlaneGeometry(700, 700).rotateX(-Math.PI / 2), std('#ffffff', { map: groundTex }), 0, 0, 0, site, false);
const asphalt = std('#3d4248', { roughness: 0.95 }), concrete = std('#9fa3a5', { roughness: 0.9 });
mesh(new THREE.PlaneGeometry(140, 84).rotateX(-Math.PI / 2), concrete, 4, 0.02, 2, site, false);
mesh(new THREE.PlaneGeometry(220, 12).rotateX(-Math.PI / 2), asphalt, 0, 0.03, 52, site, false);
mesh(new THREE.PlaneGeometry(26, 30).rotateX(-Math.PI / 2), asphalt, 62, 0.03, 18, site, false);
for (let i = 0; i < 12; i++) mesh(new THREE.PlaneGeometry(0.15, 5).rotateX(-Math.PI / 2), std('#e9e6da'), -40 + i * 3, 0.04, 36, site, false);
// battery containers (ESS) and transformer, west side
const essC = std('#eef0f1', { roughness: 0.6 });
for (let i = 0; i < 2; i++) { box(site, 12.2, 2.9, 2.5, essC, -56, 0, 22 + i * 5); box(site, 0.1, 1.6, 1.8, std('#3d7a52'), -49.9, 0.7, 22 + i * 5, false); }
box(site, 3.6, 2.6, 3, std('#7d8a6a'), -56, 0, 34); box(site, 3.6, 2.6, 3, std('#7d8a6a'), -50, 0, 34);
// trucks at the dock
function truck(x, z, col) {
  box(site, 2.5, 3.6, 12, std('#e9ebee', { roughness: 0.6 }), x, 0.9, z);
  box(site, 2.5, 2.6, 3, std(col, { roughness: 0.5 }), x, 0.9, z + 7.6);
  for (const dz of [-4.5, -3.2, 5.5, 7.8]) for (const dx of [-1.2, 1.2]) mesh(new THREE.CylinderGeometry(0.5, 0.5, 0.35, 14).rotateZ(Math.PI / 2), std('#1b1d20'), x + dx, 0.5, z + dz, site);
}
truck(56, 10, '#2f6db5'); truck(62, 13, '#b53a2f');
// fence + trees
{
  const pts = [[-70, -40], [76, -40], [76, 46], [-70, 46]];
  const post = new THREE.InstancedMesh(new THREE.BoxGeometry(0.08, 2.2, 0.08), std('#8b9096', { metalness: 0.6 }), 200); let n = 0; const m4 = new THREE.Matrix4();
  for (let s = 0; s < 4; s++) { const [a, b] = [pts[s], pts[(s + 1) % 4]]; const L = Math.hypot(b[0] - a[0], b[1] - a[1]); const k = Math.floor(L / 3.6);
    for (let i = 0; i < k && n < 200; i++) { m4.setPosition(a[0] + (b[0] - a[0]) * i / k, 1.1, a[1] + (b[1] - a[1]) * i / k); post.setMatrixAt(n++, m4); }
    const f = mesh(new THREE.PlaneGeometry(L, 2), new THREE.MeshStandardMaterial({ color: 0x9aa0a6, transparent: true, opacity: 0.18, side: THREE.DoubleSide, depthWrite: false }), (a[0] + b[0]) / 2, 1.1, (a[1] + b[1]) / 2, site, false); f.rotation.y = -Math.atan2(b[1] - a[1], b[0] - a[0]); }
  post.count = n; site.add(post);
  const trunk = std('#5a4632'), leaf = std('#3e5a2e', { roughness: 0.9 }), leaf2 = std('#4f6b35', { roughness: 0.9 });
  for (let i = 0; i < 60; i++) { const a = rnd() * Math.PI * 2, r = 92 + rnd() * 70; const x = Math.cos(a) * r, z = Math.sin(a) * r * 0.75; const s = 0.9 + rnd() * 0.8;
    mesh(new THREE.CylinderGeometry(0.18 * s, 0.25 * s, 2.4 * s, 6), trunk, x, 1.2 * s, z, site); mesh(new THREE.IcosahedronGeometry(2.2 * s, 1), rnd() > 0.5 ? leaf : leaf2, x, 3.5 * s, z, site); }
}

/* ---------------------------------------------------------------- work floor */
box(floor, BW + 0.6, FY, BD + 0.6, std('#7c8084', { roughness: 0.9 }), 0, 0, 0);
const epoxy = canvasTex(512, 512, (g, w, h) => { g.fillStyle = '#9fb0a6'; g.fillRect(0, 0, w, h); for (let i = 0; i < 4000; i++) { g.fillStyle = `rgba(255,255,255,${rnd() * 0.06})`; g.fillRect(rnd() * w, rnd() * h, 2, 2); } });
epoxy.wrapS = epoxy.wrapT = THREE.RepeatWrapping; epoxy.repeat.set(6, 3.5);
mesh(new THREE.PlaneGeometry(BW, BD).rotateX(-Math.PI / 2), std('#ffffff', { map: epoxy, roughness: 0.45 }), 0, FY + 0.01, 0, floor, false);
// safety lanes
const lane = std('#e8c23a', { roughness: 0.6 });
for (const z of [4.2, 7.0]) mesh(new THREE.PlaneGeometry(BW - 2, 0.18).rotateX(-Math.PI / 2), lane, 0, FY + 0.02, z, floor, false);
for (const x of [1.5, 25.5]) mesh(new THREE.PlaneGeometry(0.18, 28).rotateX(-Math.PI / 2), lane, x, FY + 0.02, -10.5, floor, false);
// walls
const wallMat = std('#c9c8c2', { roughness: 0.7 }), capMat = std('#6b7076');
box(floor, BW + 0.6, WH, 0.3, wallMat, 0, FY, Z0 - 0.15); box(floor, 0.3, WH, BD + 0.6, wallMat, X0 - 0.15, FY, 0);
box(floor, BW + 0.6, 1.1, 0.3, wallMat, 0, FY, -Z0 + 0.15); box(floor, 0.3, 1.1, BD + 0.6, wallMat, -X0 + 0.15, FY, 0);
box(floor, BW + 0.6, 0.06, 0.32, capMat, 0, FY + 1.1, -Z0 + 0.15); box(floor, 0.32, 0.06, BD + 0.6, capMat, -X0 + 0.15, FY + 1.1, 0);
// steel columns
const colMat = std('#3f6fa8', { metalness: 0.4, roughness: 0.5 });
for (let x = -36; x <= 36; x += 18) for (const z of [-12.5, 12.5]) box(floor, 0.4, WH, 0.4, colMat, x, FY, z);
const glass = new THREE.MeshPhysicalMaterial({ color: 0xbfd8e6, roughness: 0.05, transparent: true, opacity: 0.16, depthWrite: false, side: THREE.DoubleSide });
const mull = std('#5c6168', { metalness: 0.6, roughness: 0.4 });
function glassWall(x, z, len, alongX, h = 3.2) {
  const g = mesh(new THREE.PlaneGeometry(len, h), glass, x, FY + h / 2, z, floor, false); if (!alongX) g.rotation.y = Math.PI / 2;
  const n = Math.max(1, Math.round(len / 2.4));
  for (let i = 0; i <= n; i++) { const o = -len / 2 + (i * len) / n; box(floor, 0.08, h, 0.08, mull, alongX ? x + o : x, FY, alongX ? z : z + o, false); }
}

// SMT lines: loader, printer, 3 pick-and-place, reflow oven, AOI, unloader
const LINES = [-21, -15.5, -10, -4.5], LX0 = -42, LX1 = -4;
const machLight = std('#e6e8ea', { roughness: 0.45 }), machDark = std('#3a3f46', { roughness: 0.5 }), machGlass = new THREE.MeshStandardMaterial({ color: 0x1d2a33, roughness: 0.15, metalness: 0.2, transparent: true, opacity: 0.7 });
const oven = std('#c9ccd0', { roughness: 0.4, metalness: 0.3 });
const lineGroups = [];
for (const lz of LINES) {
  const g = new THREE.Group(); floor.add(g); lineGroups.push(g);
  const seq = [[1.6, machDark, 1.4], [2.2, machLight, 1.6], [2.4, machLight, 1.7], [2.4, machLight, 1.7], [2.4, machLight, 1.7], [9, oven, 1.5], [1.8, machLight, 1.6], [1.6, machDark, 1.4]];
  let x = LX0;
  for (const [w, m, h] of seq) { box(g, w - 0.15, h, 1.8, m, x + w / 2, FY, lz); if (m === machLight) mesh(new THREE.BoxGeometry(w - 0.5, 0.5, 1.82), machGlass, x + w / 2, FY + h - 0.45, lz, g, false); x += w; }
  box(g, LX1 - LX0, 0.06, 0.45, std('#9aa1a9', { metalness: 0.6 }), (LX0 + LX1) / 2, FY + 0.95, lz, false);
  for (let k = 0; k < 4; k++) box(g, 0.7, 2.6, 0.1, std('#1e2a36'), LX0 + 4 + k * 6, FY + 1.6, lz - 0.95, false);
}
const BOARDS_PER = 18;
const boards = new THREE.InstancedMesh(new THREE.BoxGeometry(0.3, 0.03, 0.22), std('#1f8a4c', { roughness: 0.5 }), LINES.length * BOARDS_PER);
boards.castShadow = false; floor.add(boards);
const boardPhase = []; for (let i = 0; i < LINES.length * BOARDS_PER; i++) boardPhase.push(i % BOARDS_PER / BOARDS_PER + rnd() * 0.02);

// assembly benches
const bench = std('#d8d4c8', { roughness: 0.6 }), lamp = new THREE.MeshStandardMaterial({ color: 0xffffff, emissive: 0xfff3d6, emissiveIntensity: 0.8 });
for (let r = 0; r < 4; r++) for (let c = 0; c < 3; c++) {
  const x = 6 + c * 6.6, z = -21 + r * 5;
  box(floor, 5.4, 0.06, 1.2, bench, x, FY + 0.88, z); box(floor, 5.2, 0.86, 0.06, std('#9b978d'), x, FY, z + 0.55, false);
  box(floor, 5.4, 0.05, 0.3, lamp, x, FY + 2.1, z - 0.35, false);
  for (const o of [-2.6, 2.6]) box(floor, 0.06, 1.25, 0.06, mull, x + o, FY + 0.88, z - 0.5, false);
  for (let k = 0; k < 3; k++) box(floor, 0.4, 0.12, 0.3, std(['#2f6db5', '#e0a630', '#3d8a5a'][k]), x - 1.6 + k * 1.6, FY + 0.94, z - 0.2, false);
}
// warehouse: pallet racks + forklift
const beam = std('#e2742b', { metalness: 0.3, roughness: 0.5 }), upright = std('#2f5f9e', { metalness: 0.4, roughness: 0.5 });
const cart = [std('#b9946a'), std('#c9a578'), std('#a7845c'), std('#d7d2c6')];
for (const rx of [30, 36, 42]) {
  for (let k = 0; k <= 8; k++) box(floor, 0.12, 6.2, 0.12, upright, rx, FY, -23 + k * 3.2);
  for (let k = 0; k <= 8; k++) box(floor, 0.12, 6.2, 0.12, upright, rx + 1.4, FY, -23 + k * 3.2);
  for (const lvl of [0.2, 2.2, 4.2]) { box(floor, 0.1, 0.14, 25.6, beam, rx, FY + lvl, -10.2, false); box(floor, 0.1, 0.14, 25.6, beam, rx + 1.4, FY + lvl, -10.2, false);
    for (let k = 0; k < 8; k++) if (rnd() > 0.15) box(floor, 1.1, 1.3 + rnd() * 0.4, 2.6, cart[(k + Math.round(lvl)) % 4], rx + 0.7, FY + lvl + 0.15, -21.4 + k * 3.2); }
}
const fork = new THREE.Group(); floor.add(fork);
box(fork, 1.2, 1.1, 2.2, std('#f0b429', { roughness: 0.5 }), 0, 0.3, 0); box(fork, 1.1, 1.2, 0.9, std('#2b2e33'), 0, 1.4, -0.4);
box(fork, 0.08, 2.6, 0.08, std('#2b2e33'), -0.4, 0.3, 1.15); box(fork, 0.08, 2.6, 0.08, std('#2b2e33'), 0.4, 0.3, 1.15);
box(fork, 0.15, 0.05, 1.1, std('#55595f'), -0.3, 0.45, 1.7); box(fork, 0.15, 0.05, 1.1, std('#55595f'), 0.3, 0.45, 1.7);
box(fork, 1.0, 0.9, 1.0, cart[1], 0, 0.5, 1.7);
for (const [dx, dz] of [[-0.6, -0.7], [0.6, -0.7], [-0.6, 0.8], [0.6, 0.8]]) mesh(new THREE.CylinderGeometry(0.28, 0.28, 0.2, 12).rotateZ(Math.PI / 2), std('#1b1d20'), dx, 0.28, dz, fork);
const forkPath = [new V3(33.7, FY, 2), new V3(33.7, FY, -20), new V3(39.7, FY, -20), new V3(39.7, FY, 2)];
let forkSeg = 0, forkWait = 0; fork.position.copy(forkPath[0]);
// dock doors
for (let i = 0; i < 3; i++) box(floor, 3.4, 4, 0.12, std('#8f969d', { metalness: 0.5 }), 33 + i * 5, FY, Z0 + 0.2, false);
// compressor room (glass) and office
glassWall(-29.6, 15, 20, false); glassWall(-37.3, 4.9, 15.4, true);
const compBlue = std('#2f6db5', { roughness: 0.45 }), tankMat = std('#c8ccd1', { metalness: 0.5, roughness: 0.35 });
for (let i = 0; i < 3; i++) { box(floor, 2.4, 2.0, 1.6, compBlue, -42 + i * 3.4, FY, 10.5); box(floor, 2.4, 0.1, 1.6, std('#e8eaec'), -42 + i * 3.4, FY + 2.0, 10.5, false); }
for (let i = 0; i < 2; i++) mesh(new THREE.CylinderGeometry(0.75, 0.75, 3.2, 20), tankMat, -41.5 + i * 2.2, FY + 1.6, 19.5, floor);
box(floor, 1.6, 1.8, 1.2, std('#dfe2e5'), -35, FY, 19.5);
mesh(new THREE.CylinderGeometry(0.12, 0.12, 13, 10).rotateZ(Math.PI / 2), std('#3a7fc1', { metalness: 0.5 }), -38, FY + 2.6, 14, floor);
const carpet = std('#2c3442', { roughness: 0.95 });
mesh(new THREE.PlaneGeometry(24, 16).rotateX(-Math.PI / 2), carpet, -16.5, FY + 0.02, 16.5, floor, false);
glassWall(-16.5, 8.5, 24, true); glassWall(-4.5, 16.5, 16, false);
const desk = std('#e9e7e1', { roughness: 0.5 }), scr = new THREE.MeshStandardMaterial({ color: 0x0b1118, emissive: 0x4fa3ff, emissiveIntensity: 0.5 });
for (let r = 0; r < 2; r++) for (let c = 0; c < 3; c++) { const x = -25 + c * 5, z = 12.5 + r * 4; box(floor, 3.4, 0.06, 1.2, desk, x, FY + 0.74, z); box(floor, 3.2, 0.72, 0.06, std('#c9c6bf'), x, FY, z + 0.5, false); mesh(new THREE.BoxGeometry(1.0, 0.6, 0.04), scr, x, FY + 1.15, z - 0.3, floor, false); }
box(floor, 4.5, 0.08, 2, std('#6b4f36', { roughness: 0.5 }), -10, FY + 0.74, 19); box(floor, 4.3, 0.72, 1.8, std('#4d3a29'), -10, FY, 19, false);
mesh(new THREE.PlaneGeometry(4.4, 2.2), new THREE.MeshStandardMaterial({ color: 0x0b1118, emissive: 0x3f8ccf, emissiveIntensity: 0.6 }), -10, FY + 2.0, 24.6, floor, false).rotation.y = Math.PI;

/* ---------------------------------------------------------------- roof: metal deck + PV */
const deckTex = canvasTex(256, 64, (g, w, h) => { g.fillStyle = '#b7bcc1'; g.fillRect(0, 0, w, h); for (let x = 0; x < w; x += 16) { g.fillStyle = '#9aa1a8'; g.fillRect(x, 0, 3, h); g.fillStyle = '#cfd4d8'; g.fillRect(x + 3, 0, 2, h); } });
deckTex.wrapS = deckTex.wrapT = THREE.RepeatWrapping; deckTex.repeat.set(BW / 4, BD / 4);
box(roof, BW + 0.6, 0.5, BD + 0.6, std('#ffffff', { map: deckTex, metalness: 0.45, roughness: 0.5 }), 0, 0, 0);
box(roof, BW + 0.6, 0.6, 0.25, std('#9aa1a8', { metalness: 0.5 }), 0, 0.5, Z0 - 0.1); box(roof, BW + 0.6, 0.6, 0.25, std('#9aa1a8', { metalness: 0.5 }), 0, 0.5, -Z0 + 0.1);
// skylight strips
const sky = new THREE.MeshPhysicalMaterial({ color: 0xd9eef7, roughness: 0.2, transparent: true, opacity: 0.55 });
for (const z of [-12.5, 12.5]) mesh(new THREE.BoxGeometry(76, 0.12, 1.4), sky, -4, 0.56, z, roof, false);
// PV: 3 blocks of rows separated by the skylights and a maintenance walkway
const pvRows = [];
const bands = [[-23.2, -14.2], [-10.8, 10.8], [14.2, 23.2]];
for (const [a, b] of bands) for (let z = a; z <= b + 0.01; z += 2.35) pvRows.push({ x0: -42.6, z, n: 34 }, { x0: -2.6, z, n: 32 });
const pv = pvArray(roof, pvRows, { y: 0.95, tilt: 0.09 });
const kWp = Math.round(pv.index.length * 0.58);
// roof inverters (one tripped)
const INV_X = 40.6, invMat = std('#e9ecef', { roughness: 0.5 }), invBad = new THREE.MeshStandardMaterial({ color: 0x3a0d0a, emissive: 0xff3b2f, emissiveIntensity: 1.4 });
const invOk = new THREE.MeshStandardMaterial({ color: 0x0a1a10, emissive: 0x3cff9a, emissiveIntensity: 1.2 });
let badLed = null;
for (let i = 0; i < 8; i++) { const z = -21 + i * 6; box(roof, 0.9, 1.2, 0.45, invMat, INV_X, 0.5, z); const l = mesh(new THREE.BoxGeometry(0.3, 0.08, 0.02), i === 6 ? invBad : invOk, INV_X, 1.45, z + 0.24, roof, false); if (i === 6) badLed = l; }
// panels fed by R-07 shown offline (darker)
const offCol = new THREE.Color('#0e1320');
for (const p of pv.index) if (p.x > -2.7 && p.z > 13 && p.z < 17.5) pv.tint(p.i, offCol);
// turbine ventilators + exhaust fans
const vents = [];
for (let i = 0; i < 6; i++) { const v = mesh(new THREE.CylinderGeometry(0.45, 0.35, 0.8, 14), std('#c7ccd2', { metalness: 0.7, roughness: 0.3 }), 43.4, 0.95, -20 + i * 8, roof); vents.push(v); }
for (let i = 0; i < 3; i++) box(roof, 2.4, 1.3, 2.4, std('#d4d7da', { roughness: 0.5 }), 36.6, 0.5, -18 + i * 18);
// cable trays to the inverters
for (const z of [-17, -4, 9, 20]) box(roof, 4, 0.1, 0.3, std('#9aa1a9', { metalness: 0.6 }), 38, 0.55, z, false);

/* guides between layers */
const guideMat = new THREE.LineDashedMaterial({ color: 0x9fd6ff, dashSize: 0.6, gapSize: 0.45, transparent: true, opacity: 0.7 });
const guides = [[X0 - 0.3, Z0 - 0.3], [-X0 + 0.3, Z0 - 0.3], [-X0 + 0.3, -Z0 + 0.3], [X0 - 0.3, -Z0 + 0.3]].map(([x, z]) => {
  const l = new THREE.Line(new THREE.BufferGeometry().setFromPoints([new V3(x, ROOF_CLOSED, z), new V3(x, ROOF_CLOSED + 1, z)]), guideMat); scene.add(l); return l;
});

/* highlights per persona */
function frameBox(w, h, d, x, y, z, color, parent = floor) {
  const e = new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.BoxGeometry(w, h, d)), new THREE.LineBasicMaterial({ color, transparent: true, opacity: 0 }));
  e.position.set(x, y, z); parent.add(e); return e;
}
const HL = {
  inv: frameBox(3, 2.4, 3, INV_X, 1.2, 15, 0xff5a4a, roof),
  offline: frameBox(38, 1.6, 5.4, 15.4, 1.2, 15.4, 0xff5a4a, roof),
  comp: frameBox(15.4, 3.6, 20, -37.3, FY + 1.8, 15, 0x2f9ee6),
  lines: frameBox(39, 3.2, 20, (LX0 + LX1) / 2, FY + 1.6, -12.75, 0xe0a630),
  ess: frameBox(14, 3.6, 9, -56, 1.8, 24.5, 0x2fb36b, site),
  pv: frameBox(86, 1.8, 48, -2, 1.2, 0, 0x2fb36b, roof),
};
const SHOW = { plant: ['offline', 'lines'], maint: ['inv', 'comp'], shift: ['lines'], owner: ['pv', 'ess'] };
let shown = [];

/* ---------------------------------------------------------------- personas (sample data) */
const C = { plant: '#2f9ee6', maint: '#e0663a', shift: '#e0a630', owner: '#2fb36b' };
const AI = { pe: ['Wei Jie', ' · AI Platform Engineer', '#1aa3c4'], ops: ['Ravi', ' · AI Field Ops', '#f08a24'], mgr: ['Aisyah', ' · AI Energy Manager', '#7c5ce0'] };
const ai = (k, text, extra = {}) => ({ who: AI[k][0], role: AI[k][1], color: AI[k][2], text, ...extra });
const H12 = ['06', '', '07', '', '08', '', '09', '', '10', '', '11', '11:30'];

const personas = [
  {
    id: 'plant', name: 'Tan Mei Ling', role: 'Plant Manager', short: 'Plant', color: C.plant, view: 'both',
    cam: { t: [0, 13, 4], r: 150, phi: 61, theta: 32 },
    greet: 'Good morning, Mei Ling. Lines 1 to 4 are on plan. Rooftop solar covers about a quarter of the plant at midday, with one roof inverter down since 10:52.',
    tiles: [
      { l: 'Plant load', v: '1,580', u: 'kW', d: 'Lines 1–4 running' },
      { l: 'Rooftop solar', v: '414', u: 'kW', d: '1 of 8 inverters offline · −96 kW', tone: 'warn' },
      { l: 'Energy per 1,000 boards', v: '41.2', u: 'kWh', d: '▼ 3% vs October', tone: 'good' },
      { l: 'Max demand today', v: '1,710', u: 'kW', d: 'Contract limit 1,900 kW', tone: 'good' },
    ],
    chart: { title: 'Plant load and rooftop solar today (kW)', min: 0, max: 1800, labels: H12, series: [
      { name: 'Plant load', color: '#7f8a97', values: [760, 820, 1120, 1380, 1490, 1530, 1550, 1570, 1585, 1590, 1580, 1580] },
      { name: 'Solar', color: C.plant, area: true, values: [8, 40, 95, 165, 240, 310, 370, 430, 480, 510, 418, 414] }] },
    feed: [
      ai('pe', 'Roof inverter R-07 tripped on over-temperature at 10:52, taking 96 kW of rooftop solar offline. Its cooling fan stopped drawing current last night, so a remote restart would trip again.'),
      ai('ops', 'Hafiz\'s team has the fan replacement booked for 14:00. The roof work permit is with Safety.', { actions: [{ label: 'View work order', toast: 'WO-311 opened (showcase only)' }] }),
      ai('mgr', 'Compressor C2 ran at 31% load during Sunday\'s shutdown with no lines running. That points to compressed-air leaks worth about 18 kW around the clock.'),
    ],
  },
  {
    id: 'maint', name: 'Hafiz Rahman', role: 'Maintenance Engineer', short: 'Maintenance', color: C.maint, view: 'both',
    cam: { t: [2, 9, 4], r: 128, phi: 54, theta: 18 },
    greet: 'Two jobs today: the cooling fan on roof inverter R-07, and the air-leak hunt that starts on Line 2.',
    tiles: [
      { l: 'Equipment alarms', v: '1', d: 'R-07 over-temperature', tone: 'warn' },
      { l: 'Compressor load, Sunday', v: '31', u: '%', d: 'Should be under 10% with lines off', tone: 'warn' },
      { l: 'Rooftop PV availability', v: '87.5', u: '%', d: '7 of 8 inverters online' },
      { l: 'Next roof wash', v: '9 Dec', d: 'Dry-season schedule' },
    ],
    path: { title: 'Your work orders', rows: [['WO-311 · R-07 cooling fan', 'Today 14:00', 'wa'], ['WO-305 · Air-leak survey, Line 2', 'Thursday', ''], ['WO-298 · PV wash, blocks A–D', '9 Dec', ''], ['WO-290 · Compressor C1 service', 'Done', 'ok']] },
    chart: { title: 'Compressor power, last 7 days (kW, daily average)', min: 0, max: 220, labels: ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'], series: [{ name: 'C1–C3', color: C.maint, area: true, values: [182, 178, 185, 180, 176, 121, 62] }] },
    feed: [
      ai('pe', 'R-07 fan current fell to 0 A at 23:40 last night, and the heatsink reached 86 °C before the trip. Replace the fan before restarting.', { actions: [{ label: 'Confirm fan replacement', primary: true, doneLabel: 'Confirmed', toast: 'WO-311 confirmed for 14:00' }] }),
      ai('ops', 'Spare fan is in store B3, bin 14. The roof permit is pending with Safety; I will ping you when it is approved.'),
    ],
  },
  {
    id: 'shift', name: 'Kumar', role: 'Shift Supervisor, Lines 1–4', short: 'Shift', color: C.shift, view: 'floor',
    cam: { t: [-20, 1.5, -9], r: 58, phi: 50, theta: 24 },
    greet: 'Your lines are 1 to 4. Solar peaks between 11:00 and 14:00 today, a good window for the reflow oven warm-up on Line 4.',
    tiles: [
      { l: 'Lines running', v: '4 / 4', tone: 'good', d: 'No stops this shift' },
      { l: 'Boards this shift', v: '18,240', d: '▲ 2% vs plan', tone: 'good' },
      { l: 'Line power now', v: '612', u: 'kW', d: 'Lines 1–4 only' },
      { l: 'Peak warning', v: '13:00', d: 'Line 3 changeover + oven start', tone: 'warn' },
    ],
    path: { title: 'Lines', rows: [['Line 1 · SMT', '154 kW · running', 'ok'], ['Line 2 · SMT', '148 kW · running', 'ok'], ['Line 3 · SMT', '162 kW · changeover 13:00', 'wa'], ['Line 4 · SMT', '148 kW · running', 'ok']] },
    feed: [
      ai('mgr', 'If Line 3\'s changeover and the Line 4 oven warm-up both start at 13:00, the plant reaches about 1,880 kW, close to the 1,900 kW contract limit. Start the oven at 12:30 and the battery covers the rest.', { actions: [{ label: 'Move oven start to 12:30', primary: true, doneLabel: 'Moved', toast: 'Line 4 oven warm-up moved to 12:30' }] }),
      ai('pe', 'A roof inverter is down until about 15:00. Your lines are not affected; the grid covers the gap.'),
    ],
  },
  {
    id: 'owner', name: 'Ong Kah Wai', role: 'Managing Director', short: 'Owner', color: C.owner, view: 'roof',
    cam: { t: [-6, 9, 0], r: 132, phi: 50, theta: 36 },
    greet: 'Solar and battery saved about RM 44,900 in November so far. Your EU customer\'s sustainability questionnaire is ready to send.',
    tiles: [
      { l: 'Bill savings, Nov', v: 'RM 30.1k', d: 'Illustrative tariff' },
      { l: 'Demand charge avoided', v: 'RM 14.8k', d: 'Battery peak shaving' },
      { l: 'Renewable share', v: '9.4', u: '%', d: 'Of plant energy, month to date' },
      { l: 'Payback progress', v: '46', u: '%', d: 'Year 2.6 of 5.6' },
    ],
    chart: { title: 'Savings per month, solar + battery (RM thousand)', min: 35, max: 50, fmt: (v) => v.toFixed(0), labels: ['Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov'], series: [{ name: 'Savings', color: C.owner, area: true, values: [41.2, 43.5, 44.0, 42.1, 45.3, 44.9] }] },
    feed: [
      ai('mgr', 'Your EU customer asked for renewable share and Scope 2 data per product. I drafted the answers from metered data: 9.4% on-site solar this month and 41.2 kWh per 1,000 boards.', { actions: [{ label: 'Send to customer', primary: true, doneLabel: 'Sent', toast: 'Questionnaire sent (showcase only)' }, { label: 'Review first', toast: 'Opened for review (showcase only)' }] }),
      ai('pe', 'One roof inverter is down today for a fan replacement. Expected loss is about 320 kWh, roughly RM 120.'),
    ],
  },
];

runShowcase(world, {
  brand: { logo: 'P3', color: '#2f6db5', title: 'PN-3 Electronics Plant · Energy Console', sub: 'Delivered by Cahaya Solar (fictional) · sample data' },
  footnote: 'Showcase with sample data. Each role sees its own console on the same platform data; the live demo is the solar farm.',
  personas, roofClosedY: ROOF_CLOSED, roofOpenY: ROOF_OPEN,
  cams: {
    intro: { t: [0, 8, 0], r: 210, phi: 60, theta: 55 },
    both: { t: [0, 13, 4], r: 150, phi: 61, theta: 32 },
    roof: { t: [-4, 9, 0], r: 112, phi: 46, theta: 30 },
    floor: { t: [-2, 1, 0], r: 104, phi: 50, theta: 30 },
  },
  people: [
    { id: 'meiling', persona: 'plant', name: 'Mei Ling', role: 'Plant Manager', color: C.plant, body: '#e9eef4', joint: C.plant, pos: [-20, 14.5], yaw: 0.4, floorY: FY },
    { id: 'hafiz', persona: 'maint', name: 'Hafiz', role: 'Maintenance', color: C.maint, body: '#e3772b', joint: '#2b2e33', pos: [-39, 13], loop: [[-39, 13], [-33, 13], [-33, 17.5], [-39, 17.5]], stops: [1, 3], speed: 1.0, floorY: FY },
    { id: 'kumar', persona: 'shift', name: 'Kumar', role: 'Shift Supervisor', color: C.shift, body: '#2c3138', joint: C.shift, pos: [-30, -7.2], loop: [[-30, -7.2], [-8, -7.2], [-8, -12.7], [-30, -12.7]], stops: [1, 3], speed: 1.1, floorY: FY },
    { id: 'ong', persona: 'owner', name: 'Mr Ong', role: 'Managing Director', color: C.owner, body: '#3a3f47', joint: C.owner, pos: [-12.5, 17.2], yaw: 2.4, floorY: FY },
    ...[[6, -19.9], [12.6, -19.9], [19.2, -14.9], [6, -9.9], [12.6, -4.9], [19.2, -9.9], [-26, -18.2], [-14, -1.8]].map((p, i) => ({ id: 'op' + i, tag: false, name: 'Operator', role: '', color: '#888', body: '#dfe7f1', joint: '#3a6ea8', pos: p, yaw: Math.PI, floorY: FY })),
  ],
  labels: [
    { text: 'SMT lines 1–4', p: [-23, 4.4, -24], layer: 'floor' },
    { text: 'Assembly', p: [12.6, 3.6, -24], layer: 'floor' },
    { text: 'Warehouse', p: [36, 7.2, -24], layer: 'floor' },
    { text: 'Compressor room', p: [-37.3, 4.4, 9], layer: 'floor' },
    { text: 'Office', p: [-16.5, 3.8, 9], layer: 'floor' },
    { text: `Rooftop PV · ${pv.index.length.toLocaleString('en-US')} modules · ${kWp} kWp`, p: [-20, 2.6, -24.5], layer: 'roof' },
    { text: 'Inverter R-07 · tripped 10:52 · −96 kW', p: [INV_X, 3, 15], layer: 'roof', warn: true },
    { text: 'Battery storage · 1 MWh', p: [-56, 4.4, 24.5], layer: 'site' },
    { text: 'Loading dock', p: [59, 5.4, 6], layer: 'site' },
  ],
  onPersona(id) { for (const k of shown) HL[k].userData.on = false; shown = SHOW[id] || []; for (const k of shown) HL[k].userData.on = true; },
  update(dt, t) {
    // boards moving along the lines
    const m4 = new THREE.Matrix4(); let n = 0;
    for (let li = 0; li < LINES.length; li++) for (let k = 0; k < BOARDS_PER; k++) {
      const ph = (boardPhase[n] + t * 0.018) % 1; const x = LX0 + 0.3 + ph * (LX1 - LX0 - 0.6);
      m4.makeTranslation(x, FY + 1.0, LINES[li]); boards.setMatrixAt(n++, m4);
    }
    boards.instanceMatrix.needsUpdate = true;
    // forklift
    if (forkWait > 0) forkWait -= dt;
    else { const tg = forkPath[(forkSeg + 1) % 4]; const d = new V3().subVectors(tg, fork.position); const L = d.length(); const step = 2.2 * dt;
      fork.rotation.y = Math.atan2(d.x, d.z);
      if (L <= step) { fork.position.copy(tg); forkSeg = (forkSeg + 1) % 4; forkWait = 1.5 + rnd() * 2; } else fork.position.addScaledVector(d.normalize(), step); }
    for (const v of vents) v.rotation.y += dt * 4;
    badLed.material.emissiveIntensity = 0.6 + (Math.sin(t * 6) > 0 ? 1.2 : 0);
    for (const k in HL) { const m = HL[k].material; const want = HL[k].userData.on ? 0.55 + Math.sin(t * 3.2) * 0.35 : 0; m.opacity += (want - m.opacity) * 0.12; HL[k].visible = m.opacity > 0.02; }
    const top = roof.position.y;
    for (const g of guides) { const p = g.geometry.attributes.position; p.setY(1, top); p.needsUpdate = true; g.computeLineDistances(); g.visible = roof.visible && top > ROOF_CLOSED + 1.5; }
  },
});

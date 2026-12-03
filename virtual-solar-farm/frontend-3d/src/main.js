import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js';
import { Sky } from 'three/addons/objects/Sky.js';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { GTAOPass } from 'three/addons/postprocessing/GTAOPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';
import { ShaderPass } from 'three/addons/postprocessing/ShaderPass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';
import { mergeGeometries } from 'three/addons/utils/BufferGeometryUtils.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { clone as cloneSkinned } from 'three/addons/utils/SkeletonUtils.js';
import { BokehPass } from 'three/addons/postprocessing/BokehPass.js';

const V3 = THREE.Vector3;
const $ = (id) => document.getElementById(id);
const ease = (k) => (k < 0.5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2);
let seed = 7;
const rnd = () => { seed = (seed * 16807) % 2147483647; return (seed - 1) / 2147483646; };

/* ---------------- renderer / scene ---------------- */
const host = $('scene');
let renderer;
try {
  renderer = new THREE.WebGLRenderer({ antialias: true });
} catch (e) {
  $('nogl').hidden = false;
  throw e;
}
const FORCE_HQ = location.hash === '#hq';
let PR = Math.min(window.devicePixelRatio, 1.75);
renderer.setPixelRatio(PR);
renderer.setSize(window.innerWidth, window.innerHeight);
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFShadowMap;
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.toneMappingExposure = 0.85;
host.appendChild(renderer.domElement);
const canvas = renderer.domElement;

const scene = new THREE.Scene();
const SUN_DIR = new V3().setFromSphericalCoords(1, THREE.MathUtils.degToRad(66), THREE.MathUtils.degToRad(70));
const sky = new Sky();
sky.scale.setScalar(1500);
{
  const u = sky.material.uniforms;
  u.turbidity.value = 6; u.rayleigh.value = 2.2; u.mieCoefficient.value = 0.006; u.mieDirectionalG.value = 0.86;
  u.sunPosition.value.copy(SUN_DIR);
}
scene.add(sky);
scene.fog = new THREE.FogExp2(0xd8ccb2, 0.0026);
const pmrem = new THREE.PMREMGenerator(renderer);
{
  const envScene = new THREE.Scene();
  envScene.add(sky.clone());
  const g = new THREE.Mesh(new THREE.CircleGeometry(400, 32), new THREE.MeshBasicMaterial({ color: 0x5e8a3e }));
  g.rotation.x = -Math.PI / 2; g.position.y = -2; envScene.add(g);
  scene.environment = pmrem.fromScene(envScene, 0.02).texture;
}
scene.environmentIntensity = 0.12;

const camera = new THREE.PerspectiveCamera(34, window.innerWidth / window.innerHeight, 0.5, 2000);
const HOME_T = new V3(6, 0, 6);
const HOME_P = new V3().setFromSphericalCoords(138, THREE.MathUtils.degToRad(52), THREE.MathUtils.degToRad(-24)).add(HOME_T);
camera.position.copy(HOME_P);
const controls = new OrbitControls(camera, canvas);
controls.target.copy(HOME_T);
controls.enableDamping = true;
controls.dampingFactor = 0.08;
controls.minDistance = 5;
controls.maxDistance = 190;
controls.maxPolarAngle = 1.38;
controls.update();

scene.add(new THREE.HemisphereLight(0xb9cfe6, 0x5b5636, 0.55));
const sun = new THREE.DirectionalLight(0xffc48a, 3.8);
sun.position.copy(SUN_DIR).multiplyScalar(160);
sun.castShadow = true;
sun.shadow.mapSize.set(4096, 4096);
Object.assign(sun.shadow.camera, { left: -105, right: 105, top: 95, bottom: -95, near: 10, far: 400 });
sun.shadow.radius = 3;
sun.shadow.bias = -0.0004;
sun.shadow.normalBias = 0.03;
scene.add(sun);

const std = (color, o = {}) => new THREE.MeshStandardMaterial({ color, roughness: 0.85, metalness: 0, ...o });
function mesh(geo, mat, x = 0, y = 0, z = 0, parent = scene, cast = true) {
  const m = new THREE.Mesh(geo, mat);
  m.position.set(x, y, z); m.castShadow = cast; m.receiveShadow = true;
  parent.add(m); return m;
}

/* ---------------- ground ---------------- */
const DETAIL_MEAN = { value: new THREE.Vector3(0.12, 0.17, 0.05) };
const DETAIL_TEX = (() => {
  const img = new Image();
  const t = new THREE.Texture(img);
  t.wrapS = t.wrapT = THREE.RepeatWrapping; t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 16;
  img.onload = () => {
    t.needsUpdate = true;
    const c = document.createElement('canvas'); c.width = c.height = 16;
    const g = c.getContext('2d'); g.drawImage(img, 0, 0, 16, 16);
    const d = g.getImageData(0, 0, 16, 16).data; let r = 0, gg = 0, b = 0;
    for (let i = 0; i < d.length; i += 4) { r += d[i]; gg += d[i + 1]; b += d[i + 2]; }
    const n = d.length / 4, col = new THREE.Color(r / n / 255, gg / n / 255, b / n / 255).convertSRGBToLinear();
    DETAIL_MEAN.value.set(col.r, col.g, col.b);
  };
  img.src = window.__GRASS_URI || '';
  return t;
})();
{
  const geo = new THREE.PlaneGeometry(460, 380, 140, 110);
  geo.rotateX(-Math.PI / 2);
  const p = geo.attributes.position;
  const col = new Float32Array(p.count * 3);
  const c = new THREE.Color();
  const n = (x, z) => Math.sin(x * 0.09) * 0.5 + Math.sin(z * 0.11 + 1.3) * 0.5 + Math.sin((x + z) * 0.05) * 0.6 + Math.sin(x * 0.31 - z * 0.27) * 0.18;
  for (let i = 0; i < p.count; i++) {
    const x = p.getX(i), z = p.getZ(i);
    const d = Math.max(Math.abs(x) - 82, -56 - z, z - 48, 0);
    const nz = n(x, z);
    p.setY(i, d > 0 ? Math.min(d * 0.05, 4.5) * (0.7 + 0.3 * nz) : 0);
    if (d > 0) { const f = Math.min(1, d / 60); c.setRGB(0.86 - f * 0.18 + nz * 0.04, 0.9 - f * 0.12 + nz * 0.03, 0.74 - f * 0.1); }
    else c.setRGB(1, 1, 1);
    col[i * 3] = c.r; col[i * 3 + 1] = c.g; col[i * 3 + 2] = c.b;
  }
  geo.setAttribute('color', new THREE.BufferAttribute(col, 3));
  geo.computeVertexNormals();
  const W = 2048, Hh = 1692;
  const cv = document.createElement('canvas'); cv.width = W; cv.height = Hh;
  const x2 = cv.getContext('2d');
  const PX = (x) => ((x + 230) / 460) * W, PZ = (z) => ((z + 190) / 380) * Hh;
  x2.fillStyle = '#6f8a3e'; x2.fillRect(0, 0, W, Hh);
  for (let i = 0; i < 60000; i++) {
    const r = rnd();
    x2.fillStyle = r < 0.33 ? 'rgba(128,140,74,0.5)' : r < 0.66 ? 'rgba(82,96,46,0.55)' : 'rgba(150,146,92,0.35)';
    x2.fillRect(rnd() * W, rnd() * Hh, 1 + rnd() * 3, 1 + rnd() * 3);
  }
  for (let x = -80, k = 0; x < 80; x += 5, k++) { if (k % 2) { x2.fillStyle = 'rgba(255,240,200,0.035)'; x2.fillRect(PX(x), PZ(-52), PX(x + 5) - PX(x), PZ(44) - PZ(-52)); } }
  for (let i = 0; i < 6; i++) for (const bx of [-47.5, 12.2]) { x2.fillStyle = 'rgba(60,70,40,0.0)'; x2.fillRect(PX(bx), PZ(-36 + i * 8.4 - 2.4), PX(bx + 35.4) - PX(bx), PZ(2.6) - PZ(-2.4)); }
  x2.fillStyle = 'rgba(160,150,128,0.5)';
  x2.fillRect(PX(-79), PZ(10), PX(79) - PX(-79), PZ(16) - PZ(10));
  x2.fillRect(PX(-2.8), PZ(-45), PX(2.8) - PX(-2.8), PZ(12) - PZ(-45));
  for (const [x, z, rx, rz] of [[-42, 30, 9, 4], [44, 24, 7, 6], [-12, 26, 12, 4]]) { x2.beginPath(); x2.ellipse(PX(x), PZ(z), PX(rx) - PX(0), PZ(rz) - PZ(0), 0, 0, Math.PI * 2); x2.fillStyle = 'rgba(168,140,98,0.28)'; x2.fill(); }
  const gt = new THREE.CanvasTexture(cv); gt.colorSpace = THREE.SRGBColorSpace; gt.anisotropy = 8;
  const groundMat = new THREE.MeshStandardMaterial({ map: gt, vertexColors: true, roughness: 1 });
  groundMat.onBeforeCompile = (sh) => {
    sh.uniforms.detailMap = { value: DETAIL_TEX }; sh.uniforms.detailMean = DETAIL_MEAN;
    sh.fragmentShader = 'uniform sampler2D detailMap; uniform vec3 detailMean;\n' + sh.fragmentShader.replace('#include <map_fragment>',
      '#include <map_fragment>\n vec3 dt1 = texture2D(detailMap, vMapUv * 115.0).rgb; vec3 dt2 = texture2D(detailMap, vMapUv * 19.0).rgb;\n diffuseColor.rgb *= mix(vec3(1.0), (dt1 * 0.7 + dt2 * 0.3) / detailMean, 0.85);');
  };
  const g = new THREE.Mesh(geo, groundMat);
  g.receiveShadow = true;
  scene.add(g);
}

/* roads (laterite) */
const GRAVEL = (() => {
  const c = document.createElement('canvas'); c.width = c.height = 512;
  const g = c.getContext('2d');
  g.fillStyle = '#9a9080'; g.fillRect(0, 0, 512, 512);
  for (let i = 0; i < 26000; i++) {
    const v = 110 + rnd() * 90, w = 1 + rnd() * 3.2;
    g.fillStyle = `rgba(${v + 8},${v},${v - 14},${0.5 + rnd() * 0.5})`;
    g.beginPath(); g.ellipse(rnd() * 512, rnd() * 512, w, w * (0.6 + rnd() * 0.4), rnd() * 3, 0, Math.PI * 2); g.fill();
  }
  for (let i = 0; i < 900; i++) { g.fillStyle = 'rgba(40,36,30,0.35)'; g.fillRect(rnd() * 512, rnd() * 512, 1.5, 1.5); }
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.wrapS = t.wrapT = THREE.RepeatWrapping; t.anisotropy = 16;
  return t;
})();
function road(cx, cz, w, d) {
  const t = GRAVEL.clone(); t.needsUpdate = true; t.repeat.set(w / 5, d / 5);
  mesh(new THREE.BoxGeometry(w, 0.06, d), new THREE.MeshStandardMaterial({ map: t, roughness: 0.95 }), cx, 0.03, cz, scene, false);
}
road(0, 13, 158, 5);
road(0, -16, 4.5, 58);
road(-42, 20, 4, 10);
road(44, 18.5, 4, 7);

/* fence */
{
  const posts = [];
  const X = 80, Z0 = -52, Z1 = 44;
  for (let x = -X; x <= X; x += 4) { posts.push([x, Z0]); posts.push([x, Z1]); }
  for (let z = Z0 + 4; z < Z1; z += 4) { posts.push([-X, z]); posts.push([X, z]); }
  const im = new THREE.InstancedMesh(new THREE.CylinderGeometry(0.08, 0.08, 2.2, 6), std('#7d8893', { metalness: 0.5, roughness: 0.5 }), posts.length);
  const m4 = new THREE.Matrix4();
  posts.forEach((p, i) => { m4.makeTranslation(p[0], 1.1, p[1]); im.setMatrixAt(i, m4); });
  im.castShadow = true; scene.add(im);
  const pts = [];
  for (const h of [0.7, 1.4, 2.1]) {
    const c = [[-X, Z0], [X, Z0], [X, Z1], [-X, Z1], [-X, Z0]];
    for (let i = 0; i < 4; i++) { pts.push(new V3(c[i][0], h, c[i][1]), new V3(c[i + 1][0], h, c[i + 1][1])); }
  }
  scene.add(new THREE.LineSegments(new THREE.BufferGeometry().setFromPoints(pts), new THREE.LineBasicMaterial({ color: 0x8a96a3 })));
}

/* oil palms (instanced, alpha-cut fronds) */
const clouds = [];
{
  const leaf = document.createElement('canvas'); leaf.width = 128; leaf.height = 512;
  const g = leaf.getContext('2d');
  g.lineCap = 'round';
  g.fillStyle = 'rgba(62,96,40,0.85)';
  g.beginPath(); g.moveTo(64, 512);
  for (let y = 512; y >= 0; y -= 16) { const t = 1 - y / 512; g.lineTo(64 + 54 * Math.pow(Math.sin(Math.PI * Math.min(1, t * 1.05)), 0.8), y - 18); }
  for (let y = 0; y <= 512; y += 16) { const t = 1 - y / 512; g.lineTo(64 - 54 * Math.pow(Math.sin(Math.PI * Math.min(1, t * 1.05)), 0.8), y - 18); }
  g.closePath(); g.fill();
  for (let y = 500; y > 8; y -= 7) {
    const t = 1 - y / 512;
    const L = 60 * Math.pow(Math.sin(Math.PI * Math.min(1, t * 1.05)), 0.7) + 4;
    for (const s of [-1, 1]) {
      const sh = 0.75 + rnd() * 0.25;
      g.strokeStyle = `rgba(${Math.round(70 * sh)},${Math.round(112 * sh)},${Math.round(44 * sh)},1)`;
      g.lineWidth = 5 * (1 - t * 0.45);
      g.beginPath(); g.moveTo(64, y); g.quadraticCurveTo(64 + s * L * 0.5, y - 10, 64 + s * L, y - 26 - rnd() * 6); g.stroke();
    }
  }
  g.strokeStyle = '#6b6a3a'; g.lineWidth = 4; g.beginPath(); g.moveTo(64, 512); g.lineTo(64, 4); g.stroke();
  const leafTex = new THREE.CanvasTexture(leaf); leafTex.colorSpace = THREE.SRGBColorSpace; leafTex.anisotropy = 8;

  const bark = document.createElement('canvas'); bark.width = 64; bark.height = 256;
  const b = bark.getContext('2d');
  b.fillStyle = '#3f372e'; b.fillRect(0, 0, 64, 256);
  for (let y = 0; y < 256; y += 16) for (let x = (y / 16) % 2 ? 0 : 8; x < 64; x += 16) {
    b.fillStyle = `rgba(${70 + rnd() * 25},${60 + rnd() * 18},${46 + rnd() * 12},1)`;
    b.beginPath(); b.moveTo(x, y + 8); b.lineTo(x + 8, y); b.lineTo(x + 16, y + 8); b.lineTo(x + 8, y + 16); b.fill();
  }
  const barkTex = new THREE.CanvasTexture(bark); barkTex.colorSpace = THREE.SRGBColorSpace; barkTex.wrapS = barkTex.wrapT = THREE.RepeatWrapping; barkTex.repeat.set(2, 3);

  const fg = new THREE.PlaneGeometry(2.4, 5.4, 4, 16);
  fg.rotateX(-Math.PI / 2); fg.translate(0, 0, 2.7);
  const fp = fg.attributes.position;
  for (let i = 0; i < fp.count; i++) {
    const x = fp.getX(i), z = fp.getZ(i), t = z / 5.4;
    fp.setY(i, fp.getY(i) + t * 1.1 - t * t * 2.6 + Math.abs(x) * 0.32 * (1 - t * 0.6));
    fp.setX(i, x * (0.35 + 0.65 * Math.sin(Math.PI * Math.min(1, t * 1.1 + 0.08))));
  }
  fg.computeVertexNormals();
  const frondMat = new THREE.MeshStandardMaterial({ map: leafTex, alphaTest: 0.32, side: THREE.DoubleSide, roughness: 0.75, color: '#e6efd6' });
  const trunkGeo = new THREE.CylinderGeometry(0.3, 0.42, 1, 10, 4); trunkGeo.translate(0, 0.5, 0);
  const trunkMat = new THREE.MeshStandardMaterial({ map: barkTex, roughness: 0.95 });

  const spots = [];
  for (let x = -120; x <= 120; x += 10) for (let z = -66; z >= -124; z -= 9) spots.push([x + (rnd() - 0.5) * 1.5, z + (rnd() - 0.5) * 1.5]);
  for (let z = -46; z <= 44; z += 11) { spots.push([-94 - rnd() * 6, z]); spots.push([94 + rnd() * 6, z]); spots.push([-106 - rnd() * 6, z + 5]); spots.push([106 + rnd() * 6, z + 5]); }
  for (let x = -100; x <= 100; x += 13) if (Math.abs(x) > 8) spots.push([x + rnd() * 3, 58 + rnd() * 6]);
  const FR = 15;
  const trunks = new THREE.InstancedMesh(trunkGeo, trunkMat, spots.length);
  const fronds = new THREE.InstancedMesh(fg, frondMat, spots.length * FR);
  const m4 = new THREE.Matrix4(), q = new THREE.Quaternion(), e = new THREE.Euler(), sc = new V3(), col = new THREE.Color();
  spots.forEach(([x, z], i) => {
    const h = 4.5 + rnd() * 3, w = 1.15 + rnd() * 0.3;
    const lean = new THREE.Euler((rnd() - 0.5) * 0.08, 0, (rnd() - 0.5) * 0.08);
    q.setFromEuler(lean);
    m4.compose(new V3(x, 0, z), q, new V3(w, h, w)); trunks.setMatrixAt(i, m4);
    const top = new V3(0, h, 0).applyEuler(lean).add(new V3(x, 0, z));
    for (let k = 0; k < FR; k++) {
      const ring = k % 3;
      e.set(-0.55 + ring * 0.32 + (rnd() - 0.5) * 0.15, (k / FR) * Math.PI * 2 + rnd() * 0.3, (rnd() - 0.5) * 0.25, 'YXZ');
      q.setFromEuler(e);
      const s = (0.85 + rnd() * 0.3) * (ring === 0 ? 0.85 : 1);
      m4.compose(top, q, sc.set(s, s, s));
      fronds.setMatrixAt(i * FR + k, m4);
      col.setRGB(0.85 + rnd() * 0.2, 0.9 + rnd() * 0.15, 0.8 + rnd() * 0.15);
      fronds.setColorAt(i * FR + k, col);
    }
  });
  trunks.castShadow = fronds.castShadow = true;
  trunks.receiveShadow = fronds.receiveShadow = true;
  scene.add(trunks, fronds);

  const bushMat = std('#3f5a2b', { roughness: 0.9 });
  const bushGeo = new THREE.SphereGeometry(1, 18, 12);
  for (const [x, z, s] of [[-52, 28, 1.2], [-50, 31, 0.9], [-31, 21, 1], [52, 28, 1.1], [57, 30, 0.8], [-60, 18, 1.3], [60, 16, 1]]) {
    for (let k = 0; k < 4; k++) {
      const r = s * (0.55 + rnd() * 0.4);
      const m = mesh(bushGeo, bushMat, x + (rnd() - 0.5) * s * 1.6, r * 0.75, z + (rnd() - 0.5) * s * 1.6);
      m.scale.set(r, r * 0.8, r);
    }
  }
}

/* grass blades, far hills */
const WIND = { value: 0 };
let GRASS = null;
{
  const pos = [], colr = [], idx = [];
  let base = 0;
  for (let b = 0; b < 9; b++) {
    const yaw = rnd() * Math.PI * 2, r = rnd() * 0.22, ox = Math.cos(yaw) * r, oz = Math.sin(yaw) * r;
    const h = 0.11 + rnd() * 0.2, w = 0.02 + rnd() * 0.012, lean = 0.03 + rnd() * 0.08, ry = rnd() * Math.PI * 2;
    const cy = Math.cos(ry), sy = Math.sin(ry);
    const pts = [[-w, 0], [w, 0], [-w * 0.65, 0.4], [w * 0.65, 0.4], [-w * 0.3, 0.75], [w * 0.3, 0.75], [0, 1]];
    for (const [px, t] of pts) {
      const lz = t * t * lean;
      pos.push(ox + px * cy + lz * sy, t * h, oz - px * sy + lz * cy);
      const k = t;
      colr.push(0.07 + k * 0.13, 0.13 + k * 0.22, 0.03 + k * 0.05);
    }
    idx.push(base, base + 1, base + 2, base + 1, base + 3, base + 2, base + 2, base + 3, base + 4, base + 3, base + 5, base + 4, base + 4, base + 5, base + 6);
    base += 7;
  }
  const bg = new THREE.BufferGeometry();
  bg.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
  bg.setAttribute('color', new THREE.Float32BufferAttribute(colr, 3));
  bg.setAttribute('normal', new THREE.Float32BufferAttribute(new Array(pos.length).fill(0).map((_, i) => (i % 3 === 1 ? 1 : 0)), 3));
  bg.setIndex(idx);
  const grassMat = new THREE.MeshStandardMaterial({ vertexColors: true, side: THREE.DoubleSide, roughness: 0.85 });
  grassMat.onBeforeCompile = (sh) => {
    sh.uniforms.uTime = WIND;
    sh.vertexShader = 'uniform float uTime;\n' + sh.vertexShader.replace('#include <begin_vertex>', `#include <begin_vertex>
      vec3 ip = (instanceMatrix * vec4(0.0, 0.0, 0.0, 1.0)).xyz;
      float hh = position.y * position.y * 6.0;
      float gust = sin(uTime * 0.6 + ip.x * 0.05) * 0.5 + 0.5;
      transformed.x += sin(uTime * 1.9 + ip.x * 0.35 + ip.z * 0.22) * 0.035 * hh * (0.6 + gust);
      transformed.z += cos(uTime * 1.5 + ip.x * 0.18 + ip.z * 0.3) * 0.02 * hh;`);
  };
  const N = 70000;
  const grass = new THREE.InstancedMesh(bg, grassMat, N);
  const m4 = new THREE.Matrix4(), q = new THREE.Quaternion(), col = new THREE.Color();
  let n = 0;
  while (n < N) {
    const x = (rnd() - 0.5) * 182, z = -60 + rnd() * 116;
    if (Math.abs(z - 13) < 2.8 || (Math.abs(x) < 2.4 && z < 13 && z > -45)) continue;
    if (x > -48.5 && x < -35.5 && z > 19.3 && z < 26.8) continue;
    if (Math.abs(z - 23) < 1.4 && x > -23.2 && x < -9.8) continue;
    if (Math.hypot(x - 44, z - 24) < 4.3) continue;
    if (Math.abs(x + 42) < 2.2 && z > 15 && z < 25) continue;
    if (Math.abs(x - 44) < 2.2 && z > 15 && z < 22) continue;
    const s = 0.8 + rnd() * 0.7;
    q.setFromAxisAngle(new V3(0, 1, 0), rnd() * 6.28);
    m4.compose(new V3(x, 0, z), q, new V3(s, s * (0.7 + rnd() * 0.8), s));
    grass.setMatrixAt(n, m4);
    const dry = rnd();
    col.setRGB(0.85 + rnd() * 0.3 + (dry > 0.95 ? 0.4 : 0), 0.85 + rnd() * 0.25 + (dry > 0.95 ? 0.2 : 0), 0.8 + rnd() * 0.2);
    grass.setColorAt(n, col);
    n++;
  }
  grass.receiveShadow = true;
  scene.add(grass);
  GRASS = grass;
  const hillMat = std('#6f8a76', { roughness: 1 });
  const hillGeo = new THREE.IcosahedronGeometry(1, 5);
  for (let i = 0; i < 18; i++) {
    const a = -Math.PI + (i / 17) * Math.PI;
    const r = 380 + rnd() * 120;
    const h = mesh(hillGeo, hillMat, Math.cos(a) * r, -8, Math.sin(a) * r - 40, scene, false);
    const w = 90 + rnd() * 80; h.scale.set(w, 35 + rnd() * 45, w * 0.7); h.rotation.y = rnd() * 3;
  }
}

/* ---------------- solar arrays ---------------- */
const TILT = 0.21, H = 1.7, COLS = 34, MW = 1.02;
const BLOCKS = [{ x0: -47.2, inv0: 1, invX: -11.4 }, { x0: 12.5, inv0: 7, invX: 11.4 }];
const rowZ = (i) => -36 + i * 8.4;
const panelTex = (() => {
  const W = 300, Hh = 504;
  const c = document.createElement('canvas'); c.width = W; c.height = Hh;
  const g = c.getContext('2d');
  g.fillStyle = '#2b3038'; g.fillRect(0, 0, W, Hh);
  const cw = (W - 14) / 6, ch = (Hh - 22) / 10;
  for (let i = 0; i < 6; i++) for (let j = 0; j < 10; j++) {
    const x = 7 + i * cw + 1.2, y = 11 + j * ch + 1.2, w = cw - 2.4, h = ch - 2.4, k = 5;
    const v = 0.9 + rnd() * 0.1;
    g.fillStyle = `rgb(${Math.round(132 * v)},${Math.round(150 * v)},${Math.round(188 * v)})`;
    g.beginPath(); g.moveTo(x + k, y); g.lineTo(x + w - k, y); g.lineTo(x + w, y + k); g.lineTo(x + w, y + h - k); g.lineTo(x + w - k, y + h); g.lineTo(x + k, y + h); g.lineTo(x, y + h - k); g.lineTo(x, y + k); g.closePath(); g.fill();
    g.strokeStyle = 'rgba(160,175,205,0.16)'; g.lineWidth = 0.6;
    for (let fy = y + 2; fy < y + h; fy += 2.6) { g.beginPath(); g.moveTo(x, fy); g.lineTo(x + w, fy); g.stroke(); }
    g.strokeStyle = 'rgba(235,240,248,0.75)'; g.lineWidth = 0.9;
    for (let b = 1; b <= 9; b++) { const bx = x + (w * b) / 10; g.beginPath(); g.moveTo(bx, y); g.lineTo(bx, y + h); g.stroke(); }
  }
  g.fillStyle = 'rgba(220,225,232,0.6)'; g.fillRect(W / 2 - 18, 2, 36, 5);
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 16;
  return t;
})();
const panelCount = 2 * 6 * COLS * 2;
const panels = new THREE.InstancedMesh(
  new THREE.BoxGeometry(0.95, 0.04, 1.6),
  new THREE.MeshPhysicalMaterial({ map: panelTex, roughness: 0.28, metalness: 0.1, clearcoat: 1, clearcoatRoughness: 0.03, envMapIntensity: 6 }),
  panelCount
);
const frames = new THREE.InstancedMesh(new THREE.BoxGeometry(1.0, 0.035, 1.66), new THREE.MeshStandardMaterial({ color: '#c9ced6', metalness: 0.85, roughness: 0.3 }), panelCount);
frames.castShadow = true; frames.receiveShadow = true; scene.add(frames);
panels.castShadow = true; panels.receiveShadow = true;
scene.add(panels);
const CLEAN = new THREE.Color('#1a2640');
const DUST = new THREE.Color('#e9cf98');
const FLASH = new THREE.Color('#38c98a');
const dirtySet = []; // {idx, x, w}
const INVERTERS = [];
{
  const dummy = new THREE.Object3D();
  let idx = 0;
  const railMat = std('#a7adb2', { metalness: 0.75, roughness: 0.42 });
  const postGeo = new THREE.BoxGeometry(0.12, 1, 0.09);
  const postPos = [];
  BLOCKS.forEach((b, bi) => {
    for (let i = 0; i < 6; i++) {
      const z = rowZ(i);
      for (let col = 0; col < COLS; col++) {
        const x = b.x0 + 0.51 + col * MW;
        for (const s of [-0.85, 0.85]) {
          dummy.position.set(x, H - s * Math.sin(TILT), z + s * Math.cos(TILT));
          dummy.rotation.set(TILT, 0, 0);
          dummy.updateMatrix();
          frames.setMatrixAt(idx, dummy.matrix);
          dummy.translateY(0.012); dummy.updateMatrix();
          panels.setMatrixAt(idx, dummy.matrix);
          panels.setColorAt(idx, CLEAN);
          if (bi === 1 && i === 2 && col >= 17) dirtySet.push({ idx, x, w: 0.75 + rnd() * 0.25, dirt: 0, flash: 0, cleaned: false });
          idx++;
        }
      }
      const len = COLS * MW, cx = b.x0 + len / 2;
      mesh(new THREE.BoxGeometry(len, 0.07, 0.07), railMat, cx, 1.36, z + 1.2);
      mesh(new THREE.BoxGeometry(len, 0.07, 0.07), railMat, cx, 1.9, z - 1.2);
      for (let x = b.x0 + 1; x < b.x0 + len; x += 4.3) { postPos.push([x, z + 1.2, 1.36]); postPos.push([x, z - 1.2, 1.9]); }
      // inverter
      const inv = new THREE.Group(); inv.position.set(b.invX, 0, z + 1.5); scene.add(inv);
      mesh(new RoundedBoxGeometry(0.95, 1.25, 0.5, 2, 0.06), std('#eef1f4', { roughness: 0.5 }), 0, 0.95, 0, inv);
      mesh(new THREE.BoxGeometry(0.1, 0.35, 0.1), std('#8a949e'), 0, 0.17, 0, inv);
      const led = mesh(new THREE.SphereGeometry(0.06, 10, 8), new THREE.MeshBasicMaterial({ color: 0x35d07f }), 0.3, 1.38, 0.26, inv, false);
      inv.userData = { id: b.inv0 + i, led };
      INVERTERS.push(inv);
    }
  });
  const pm = new THREE.InstancedMesh(postGeo, railMat, postPos.length);
  const m4 = new THREE.Matrix4();
  postPos.forEach((p, i) => { m4.compose(new V3(p[0], p[2] / 2, p[1]), new THREE.Quaternion(), new V3(1, p[2], 1)); pm.setMatrixAt(i, m4); });
  pm.castShadow = true; scene.add(pm);
  panels.instanceColor.needsUpdate = true;
}
function inv(id) { return INVERTERS.find((v) => v.userData.id === id); }

/* zone highlight */
const ZONE_C = new V3(39, 1.8, rowZ(2));
const zoneLineMat = new THREE.LineBasicMaterial({ color: 0xf5a623, transparent: true, opacity: 1 });
const zone = new THREE.Group(); zone.position.copy(ZONE_C); zone.visible = false; scene.add(zone);
zone.add(new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.BoxGeometry(18.4, 3.8, 4.4)), zoneLineMat));
const zoneFillMat = new THREE.MeshBasicMaterial({ color: 0xf5a623, transparent: true, opacity: 0.1, depthWrite: false });
zone.add(new THREE.Mesh(new THREE.BoxGeometry(18.4, 3.8, 4.4), zoneFillMat));

/* ---------------- buildings ---------------- */
function textPlate(text, w, h, bg, fg) {
  const c = document.createElement('canvas'); c.width = 512; c.height = Math.round(512 * h / w);
  const g = c.getContext('2d');
  g.fillStyle = bg; g.fillRect(0, 0, c.width, c.height);
  g.fillStyle = fg; g.font = `700 ${Math.round(c.height * 0.5)}px Inter, system-ui, sans-serif`;
  g.textAlign = 'center'; g.textBaseline = 'middle'; g.fillText(text, c.width / 2, c.height / 2 + 2);
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace;
  return new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshBasicMaterial({ map: t }));
}
{
  const b = new THREE.Group(); b.position.set(-42, 0, 23); scene.add(b);
  mesh(new THREE.BoxGeometry(12, 4.2, 7), std('#e8e4dc', { roughness: 0.7 }), 0, 2.1, 0, b);
  mesh(new THREE.BoxGeometry(12.8, 0.35, 7.8), std('#3a3f46', { roughness: 0.6 }), 0, 4.35, 0, b);
  const glass = std('#22303c', { roughness: 0.06, metalness: 0.7, emissive: '#ffb56b', emissiveIntensity: 0.08 });
  for (const x of [-4, -1.2, 3.8]) mesh(new THREE.BoxGeometry(2.2, 1.4, 0.08), glass, x, 2.5, 3.52, b);
  mesh(new THREE.BoxGeometry(1.3, 2.4, 0.08), std('#55667a'), 1.4, 1.2, 3.52, b);
  const sign = textPlate('CONTROL ROOM', 4.2, 0.6, '#1f2a37', '#ffffff'); sign.position.set(1.4, 3.35, 3.57); b.add(sign);
  mesh(new THREE.BoxGeometry(1.4, 0.8, 1), std('#d5dbe1'), -3.5, 4.9, -1.5, b);
  mesh(new THREE.BoxGeometry(1.4, 0.8, 1), std('#d5dbe1'), -1.6, 4.9, -1.5, b);
  for (let i = 0; i < 4; i++) { const p = mesh(new THREE.BoxGeometry(1.6, 0.05, 1.0), std('#1d3d78', { metalness: 0.3, roughness: 0.25 }), 2 + i * 1.7, 4.9, 1.2, b); p.rotation.x = 0.25; }
}
{ // ESS containers + transformer
  for (const x of [-20, -13]) {
    const g = new THREE.Group(); g.position.set(x, 0, 23); scene.add(g);
    mesh(new THREE.BoxGeometry(6.06, 2.6, 2.44), std('#dcdeda', { roughness: 0.6 }), 0, 1.3, 0, g);
    for (let k = -2.7; k <= 2.7; k += 0.45) mesh(new THREE.BoxGeometry(0.06, 2.4, 0.04), std('#c9ccc8'), k, 1.3, 1.23, g, false);
    mesh(new THREE.BoxGeometry(6.08, 0.12, 2.46), std('#4f7d63'), 0, 2.2, 0, g, false);
  }
  const t = new THREE.Group(); t.position.set(-4.5, 0, 24); scene.add(t);
  mesh(new THREE.BoxGeometry(2.8, 2.2, 2), std('#7b8e86'), 0, 1.1, 0, t);
  for (let k = -1.2; k <= 1.2; k += 0.3) mesh(new THREE.BoxGeometry(0.05, 1.7, 0.5), std('#6b7d75'), k, 1.1, 1.2, t);
  for (const x of [-0.8, 0, 0.8]) mesh(new THREE.CylinderGeometry(0.1, 0.14, 0.7, 8), std('#c9b98a'), x, 2.5, 0, t);
}
{
  const poleM = std('#8d9399', { metalness: 0.7, roughness: 0.45 });
  const headM = std('#2e3237', { roughness: 0.4 });
  const lensM = new THREE.MeshStandardMaterial({ color: '#fff3dc', emissive: '#ffe2b0', emissiveIntensity: 0.6 });
  for (let x = -66; x <= 66; x += 22) {
    const p = new THREE.Group(); p.position.set(x, 0, 16.8); scene.add(p);
    mesh(new THREE.CylinderGeometry(0.07, 0.11, 7.5, 10), poleM, 0, 3.75, 0, p);
    mesh(new THREE.BoxGeometry(0.08, 0.08, 1.6), poleM, 0, 7.4, -0.75, p);
    mesh(new THREE.BoxGeometry(0.32, 0.12, 0.7), headM, 0, 7.35, -1.5, p);
    mesh(new THREE.BoxGeometry(0.26, 0.02, 0.6), lensM, 0, 7.28, -1.5, p, false);
  }
  for (const [x, z] of [[-79, -51], [79, -51], [-79, 43], [79, 43]]) {
    const p = new THREE.Group(); p.position.set(x, 0, z); scene.add(p);
    mesh(new THREE.CylinderGeometry(0.06, 0.09, 6, 10), poleM, 0, 3, 0, p);
    mesh(new THREE.BoxGeometry(0.22, 0.2, 0.45), std('#e7e8e6', { roughness: 0.35 }), 0, 5.8, 0.15, p);
  }
}
const PAD = new V3(44, 0, 24);
{
  const c = document.createElement('canvas'); c.width = c.height = 256;
  const g = c.getContext('2d');
  g.fillStyle = '#2b323b'; g.fillRect(0, 0, 256, 256);
  g.strokeStyle = '#ffc928'; g.lineWidth = 10; g.beginPath(); g.arc(128, 128, 110, 0, Math.PI * 2); g.stroke();
  g.fillStyle = '#ffffff'; g.fillRect(84, 64, 22, 128); g.fillRect(150, 64, 22, 128); g.fillRect(84, 118, 88, 20);
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace;
  mesh(new THREE.CylinderGeometry(4, 4.2, 0.14, 48), std('#2b323b'), PAD.x, 0.07, PAD.z, scene, false);
  const top = new THREE.Mesh(new THREE.CircleGeometry(3.9, 48), new THREE.MeshStandardMaterial({ map: t, roughness: 0.9 }));
  top.rotation.x = -Math.PI / 2; top.position.set(PAD.x, 0.15, PAD.z); top.receiveShadow = true; scene.add(top);
  mesh(new RoundedBoxGeometry(1.6, 1.1, 1.2, 2, 0.1), std('#e3e7eb'), PAD.x + 5.4, 0.55, PAD.z - 1.5);
}

/* ---------------- drone ---------------- */
const drone = new THREE.Group();
const rotors = [];
{
  const white = std('#f4f6f8', { roughness: 0.4 });
  const dark = std('#2a2f36', { roughness: 0.5 });
  mesh(new RoundedBoxGeometry(0.7, 0.2, 0.7, 3, 0.08), white, 0, 0, 0, drone);
  mesh(new THREE.SphereGeometry(0.1, 12, 10), dark, 0, -0.14, 0.26, drone);
  for (let i = 0; i < 4; i++) {
    const a = Math.PI / 4 + (i * Math.PI) / 2;
    const ax = Math.sin(a) * 0.62, az = Math.cos(a) * 0.62;
    const arm = mesh(new THREE.BoxGeometry(0.08, 0.06, 0.62), dark, ax / 2, 0, az / 2, drone); arm.rotation.y = a;
    mesh(new THREE.CylinderGeometry(0.07, 0.07, 0.12, 10), dark, ax, 0.06, az, drone);
    const r = mesh(new THREE.CylinderGeometry(0.32, 0.32, 0.012, 24), new THREE.MeshBasicMaterial({ color: 0x9aa4ae, transparent: true, opacity: 0.45, depthWrite: false }), ax, 0.13, az, drone, false);
    const blade = mesh(new THREE.BoxGeometry(0.62, 0.01, 0.06), dark, 0, 0.005, 0, r, false);
    rotors.push(r);
  }
  const led = mesh(new THREE.SphereGeometry(0.05, 8, 6), new THREE.MeshBasicMaterial({ color: 0x36e08a }), 0, 0.12, -0.34, drone, false);
  drone.userData.led = led;
}
drone.scale.setScalar(2.3);
drone.position.set(PAD.x, 0.6, PAD.z);
scene.add(drone);
const beam = new THREE.Mesh(
  new THREE.ConeGeometry(3.2, 9, 40, 1, true),
  new THREE.MeshBasicMaterial({ color: 0xffc23d, transparent: true, opacity: 0.16, depthWrite: false, side: THREE.DoubleSide })
);
beam.visible = false; scene.add(beam);
let droneSpin = 0;

/* ---------------- cleaning robot ---------------- */
const ROBOT_PARK = 48.2;
const robot = new THREE.Group();
{
  const z = rowZ(2);
  const n = new V3(0, Math.cos(TILT), Math.sin(TILT));
  robot.position.set(ROBOT_PARK, H, z).addScaledVector(n, 0.2);
  robot.rotation.x = TILT;
  mesh(new RoundedBoxGeometry(0.45, 0.28, 3.8, 2, 0.06), std('#eef1f4', { roughness: 0.5 }), 0, 0.06, 0, robot);
  mesh(new THREE.BoxGeometry(0.47, 0.06, 3.82), std('#1aa3c4'), 0, 0.2, 0, robot, false);
  const brush = mesh(new THREE.CylinderGeometry(0.11, 0.11, 3.7, 12), std('#ff9b3d'), -0.3, -0.05, 0, robot);
  brush.rotation.x = Math.PI / 2;
  robot.userData.brush = brush;
  scene.add(robot);
}

/* ---------------- characters ---------------- */
const gradMap = (() => {
  const t = new THREE.DataTexture(new Uint8Array([120, 120, 120, 255, 190, 190, 190, 255, 255, 255, 255, 255]), 3, 1);
  t.minFilter = t.magFilter = THREE.NearestFilter; t.needsUpdate = true; return t;
})();
const toon = (color, o = {}) => new THREE.MeshToonMaterial({ color, gradientMap: gradMap, ...o });
const OUT = new THREE.MeshBasicMaterial({ color: 0x1e2230, side: THREE.BackSide });
function part(parent, geo, mat, x, y, z, outline = 0.05) {
  const m = new THREE.Mesh(geo, mat);
  m.position.set(x, y, z); m.castShadow = true; parent.add(m);
  if (outline) { const o = new THREE.Mesh(geo, OUT); o.scale.setScalar(1 + outline); m.add(o); }
  return m;
}

const BLOB_TEX = (() => {
  const c = document.createElement('canvas'); c.width = c.height = 128;
  const g = c.getContext('2d'); const gr = g.createRadialGradient(64, 64, 4, 64, 64, 62);
  gr.addColorStop(0, 'rgba(20,30,20,0.9)'); gr.addColorStop(1, 'rgba(20,30,20,0)');
  g.fillStyle = gr; g.fillRect(0, 0, 128, 128);
  return new THREE.CanvasTexture(c);
})();
function makeCharacter(cfg) {
  const root = new THREE.Group();
  const body = new THREE.Group(); body.scale.setScalar(1.7); root.add(body);
  const M = (c, r = 0.8, o = {}) => new THREE.MeshStandardMaterial({ color: c, roughness: r, ...o });
  const skin = M(cfg.skin, 0.55), top = M(cfg.top, 0.82), pants = M(cfg.pants, 0.88), shoe = M(cfg.shoes, 0.45), hair = M(cfg.hair, 0.55);
  const sleeve = cfg.sleeve ? M(cfg.sleeve, 0.82) : top;
  const add = (parent, geo, mat, x, y, z) => { const m = new THREE.Mesh(geo, mat); m.position.set(x, y, z); m.castShadow = true; m.receiveShadow = true; parent.add(m); return m; };
  const legs = [], knees = [];
  for (const s of [-1, 1]) {
    const hip = new THREE.Group(); hip.position.set(s * 0.09, 0.92, 0); body.add(hip);
    add(hip, new THREE.CapsuleGeometry(0.072, 0.3, 6, 14), pants, 0, -0.21, 0);
    const knee = new THREE.Group(); knee.position.y = -0.43; hip.add(knee);
    add(knee, new THREE.CapsuleGeometry(0.056, 0.3, 6, 14), pants, 0, -0.21, 0);
    add(knee, new RoundedBoxGeometry(0.1, 0.07, 0.25, 3, 0.03), shoe, 0, -0.455, 0.05);
    legs.push(hip); knees.push(knee);
  }
  add(body, new THREE.SphereGeometry(0.15, 24, 16), pants, 0, 0.96, 0).scale.set(1.08, 0.62, 0.78);
  const prof = [[0.001, 0.94], [0.135, 0.955], [0.142, 1.05], [0.158, 1.2], [0.172, 1.33], [0.162, 1.42], [0.1, 1.47], [0.05, 1.49], [0.001, 1.495]].map((p) => new THREE.Vector2(p[0], p[1]));
  add(body, new THREE.LatheGeometry(prof, 32), top, 0, 0, 0).scale.z = 0.7;
  if (cfg.vest) {
    const vp = [[0.15, 1.0], [0.152, 1.05], [0.168, 1.2], [0.182, 1.33], [0.17, 1.42], [0.12, 1.46]].map((p) => new THREE.Vector2(p[0], p[1]));
    const v = add(body, new THREE.LatheGeometry(vp, 32), M(cfg.vest, 0.7, { side: THREE.DoubleSide }), 0, 0, 0); v.scale.z = 0.72;
    const refl = M('#e4e8ea', 0.35, { metalness: 0.4, emissive: '#ffffff', emissiveIntensity: 0.05 });
    for (const y of [1.12, 1.26]) { const r = add(body, new THREE.CylinderGeometry(0.168 + (y - 1.12) * 0.09, 0.166 + (y - 1.12) * 0.09, 0.028, 32, 1, true), refl, 0, y, 0); r.scale.z = 0.73; }
  }
  if (cfg.accent) {
    const sc = add(body, new THREE.TorusGeometry(0.075, 0.022, 10, 24), M(cfg.accent, 0.6), 0, 1.47, 0.01); sc.rotation.x = Math.PI / 2; sc.scale.set(1.1, 1, 1);
  }
  add(body, new THREE.CylinderGeometry(0.042, 0.048, 0.1, 16), skin, 0, 1.53, 0);
  const head = new THREE.Group(); head.position.set(0, 1.645, 0); body.add(head);
  add(head, new THREE.SphereGeometry(0.1, 32, 24), skin, 0, 0, 0).scale.set(0.9, 1.12, 1.0);
  add(head, new THREE.SphereGeometry(0.016, 12, 8), skin, 0, -0.012, 0.098);
  for (const s of [-1, 1]) add(head, new THREE.SphereGeometry(0.02, 10, 8), skin, s * 0.09, 0, 0).scale.set(0.5, 1, 0.8);
  const capGeo = (r, th) => new THREE.SphereGeometry(r, 32, 16, 0, Math.PI * 2, 0, Math.PI * th);
  const backGeo = (r, th) => new THREE.SphereGeometry(r, 32, 16, Math.PI, Math.PI, 0, Math.PI * th);
  if (cfg.style === 'bun') {
    const c = add(head, capGeo(0.104, 0.5), hair, 0, 0.004, -0.004); c.scale.set(0.93, 1.13, 1.03); c.rotation.x = -0.32;
    add(head, backGeo(0.103, 0.7), hair, 0, 0, -0.006).scale.set(0.94, 1.13, 1.02);
    add(head, new THREE.SphereGeometry(0.048, 20, 14), hair, 0, 0.02, -0.12);
  } else if (cfg.style === 'short') {
    const c = add(head, capGeo(0.104, 0.46), hair, 0, 0.008, -0.004); c.scale.set(0.93, 1.13, 1.03); c.rotation.x = -0.25;
    add(head, backGeo(0.102, 0.6), hair, 0, 0, -0.005).scale.set(0.93, 1.13, 1.02);
    const fm = M('#1c1f24', 0.3, { metalness: 0.6 });
    for (const s of [-1, 1]) { const g = add(head, new THREE.TorusGeometry(0.022, 0.0035, 6, 20), fm, s * 0.034, 0.012, 0.094); }
    add(head, new THREE.BoxGeometry(0.02, 0.004, 0.004), fm, 0, 0.014, 0.1);
  } else if (cfg.style === 'helmet') {
    add(head, backGeo(0.102, 0.62), hair, 0, 0, -0.005).scale.set(0.93, 1.13, 1.02);
    const hm = M(cfg.helmet || '#f2f2ee', 0.35);
    add(head, new THREE.SphereGeometry(0.122, 32, 14, 0, Math.PI * 2, 0, Math.PI / 2), hm, 0, 0.035, -0.004).scale.set(0.97, 0.92, 1.06);
    add(head, new THREE.CylinderGeometry(0.135, 0.14, 0.012, 32), hm, 0, 0.038, 0.012).scale.set(1, 1, 1.12);
    add(head, new THREE.BoxGeometry(0.02, 0.025, 0.2), hm, 0, 0.145, -0.005);
  }
  const arms = [], elbows = [];
  for (const s of [-1, 1]) {
    const sh = new THREE.Group(); sh.position.set(s * 0.205, 1.4, 0); body.add(sh);
    add(sh, new THREE.CapsuleGeometry(0.046, 0.2, 6, 12), sleeve, 0, -0.145, 0);
    const el = new THREE.Group(); el.position.y = -0.29; sh.add(el);
    add(el, new THREE.CapsuleGeometry(0.04, 0.19, 6, 12), sleeve, 0, -0.135, 0);
    add(el, new THREE.SphereGeometry(0.042, 14, 10), skin, 0, -0.29, 0.005).scale.set(0.75, 1.1, 0.55);
    arms.push(sh); elbows.push(el);
  }
  let prop = null;
  if (cfg.prop === 'tablet') {
    prop = new THREE.Group(); prop.position.set(-0.07, 1.06, 0.25); prop.rotation.set(-0.95, 0.2, 0); body.add(prop);
    add(prop, new RoundedBoxGeometry(0.19, 0.012, 0.26, 2, 0.006), M('#2a2d33', 0.3, { metalness: 0.6 }), 0, 0, 0);
    const scr = new THREE.Mesh(new THREE.PlaneGeometry(0.17, 0.24), new THREE.MeshBasicMaterial({ color: 0x9d8cff })); scr.rotation.x = -Math.PI / 2; scr.position.y = 0.007; prop.add(scr);
    prop.userData.screen = scr;
  } else if (cfg.prop === 'laptop') {
    prop = new THREE.Group(); prop.position.set(0, 1.0, 0.28); body.add(prop);
    const al = M('#b9bdc4', 0.3, { metalness: 0.8 });
    add(prop, new RoundedBoxGeometry(0.32, 0.016, 0.22, 2, 0.006), al, 0, 0, 0);
    const lid = new THREE.Group(); lid.position.set(0, 0.008, -0.105); lid.rotation.x = -1.8; prop.add(lid);
    add(lid, new RoundedBoxGeometry(0.32, 0.01, 0.22, 2, 0.004), al, 0, 0, 0.11);
    const scr = new THREE.Mesh(new THREE.PlaneGeometry(0.29, 0.19), new THREE.MeshBasicMaterial({ color: 0x7fe7ff })); scr.rotation.x = Math.PI / 2; scr.position.set(0, -0.006, 0.11); lid.add(scr);
    prop.userData.screen = scr;
  } else if (cfg.prop === 'remote') {
    prop = new THREE.Group(); prop.position.set(0, 1.05, 0.25); prop.rotation.x = -0.6; body.add(prop);
    add(prop, new RoundedBoxGeometry(0.2, 0.035, 0.1, 2, 0.015), M('#2a2d33', 0.4), 0, 0, 0);
    for (const s of [-1, 1]) add(prop, new THREE.CylinderGeometry(0.011, 0.011, 0.03, 8), M('#8892a0', 0.4), s * 0.055, 0.03, 0);
    const scr = new THREE.Mesh(new THREE.PlaneGeometry(0.07, 0.045), new THREE.MeshBasicMaterial({ color: 0xffc23d })); scr.rotation.x = -Math.PI / 2; scr.position.set(0, 0.019, 0); prop.add(scr);
    prop.userData.screen = scr;
  }
  const blob = new THREE.Mesh(new THREE.PlaneGeometry(2.3, 2.3), new THREE.MeshBasicMaterial({ map: BLOB_TEX, transparent: true, depthWrite: false, opacity: 0.5 }));
  blob.rotation.x = -Math.PI / 2; blob.position.y = 0.05; root.add(blob);
  const ring = new THREE.Mesh(new THREE.RingGeometry(0.85, 0.95, 64), new THREE.MeshBasicMaterial({ color: cfg.color, transparent: true, opacity: 0, depthWrite: false }));
  ring.rotation.x = -Math.PI / 2; ring.position.y = 0.06; root.add(ring);
  const hit = new THREE.Mesh(new THREE.CylinderGeometry(0.95, 0.95, 3.2, 12), new THREE.MeshBasicMaterial({ colorWrite: false, depthWrite: false }));
  hit.position.y = 1.6; root.add(hit);
  scene.add(root);
  return { root, body, legs, knees, arms, elbows, head, eyes: [], prop, ring, hit };
}

/* ---------------- agents ---------------- */
const AGENTS = {
  mgr: {
    id: 'mgr', name: 'Aisyah', role: 'Farm Manager', color: '#7c5ce0',
    blurb: 'Owns the plant numbers. Approves anything that costs money, weighing it against lost yield.',
    tools: ['list_approvals', 'decide_approval', 'get_incident', 'estimate_loss', 'get_energy_report', '+11 more'],
    home: new V3(-37, 0, 30.5), yaw: 0.35,
    cfg: { style: 'bun', skin: '#e9c3a6', hair: '#2b1f1a', top: '#2f3341', pants: '#262931', shoes: '#1d1e22', prop: 'tablet', accent: '#8b74e8' },
    holdL: [-0.25, 0.12, -1.55], holdR: null,
  },
  pe: {
    id: 'pe', name: 'Wei Jie', role: 'Platform Engineer', color: '#1aa3c4',
    blurb: 'Watches the telemetry, finds the root cause, and asks for help when the data cannot settle it.',
    tools: ['get_inverter_strings', 'rank_strings', 'query_history', 'estimate_loss', 'get_optimizers', 'handoff', '+12 more'],
    home: new V3(-27, 0, 30.5), yaw: -0.25,
    cfg: { style: 'short', skin: '#e2b897', hair: '#16171b', top: '#24434d', pants: '#3a4252', shoes: '#ecebe6', prop: 'laptop' },
    holdL: [-0.32, 0.2, -1.3], holdR: [-0.32, -0.2, -1.3],
  },
  ops: {
    id: 'ops', name: 'Ravi', role: 'Field Ops Coordinator', color: '#f08a24',
    blurb: 'Runs the field: sends drones to look, then decides whether a cleaning robot or a crew is worth sending.',
    tools: ['list_assets', 'get_weather_forecast', 'create_task', 'get_task', 'handoff', '+8 more'],
    home: new V3(35, 0, 27), yaw: -0.5,
    cfg: { style: 'helmet', skin: '#b98260', hair: '#221a15', top: '#4a5262', pants: '#5b5444', shoes: '#4b3a2a', prop: 'remote', vest: '#ef7d22', helmet: '#f3f2ed' },
    holdL: [-0.3, 0.18, -1.2], holdR: [-0.3, -0.18, -1.2],
  },
};
const agents = Object.values(AGENTS);
const pickables = [];
for (const a of agents) {
  a.char = makeCharacter({ ...a.cfg, color: a.color });
  a.root = a.char.root;
  a.root.traverse((o) => { o.userData.agent = a.id; });
  pickables.push(a.char.hit);
  Object.assign(a, { trace: [], kind: 'idle', task: '', path: [], speed: 3.4, phase: 0, yawNow: a.yaw, yawWant: a.yaw, bubble: null, nextBlink: 2 + rnd() * 3, arrive: null, lookAt: null });
}

/* ---------------- skinned character models ---------------- */
const LOOK = {
  mgr: { body: '#ece8f3', joint: '#6b55c9', glow: '#7c5ce0' },
  pe: { body: '#2b3036', joint: '#1aa3c4', glow: '#1aa3c4' },
  ops: { body: '#e3772b', joint: '#2b2e33', glow: '#000000' },
};
function attachModel(a, gltf) {
  const m = cloneSkinned(gltf.scene);
  m.updateMatrixWorld(true);
  const box = new THREE.Box3().setFromObject(m);
  const s = 2.7 / Math.max(0.01, box.max.y - box.min.y);
  m.scale.setScalar(s); m.position.y = -box.min.y * s;
  const L = LOOK[a.id];
  m.traverse((o) => {
    if (o.isMesh) {
      o.castShadow = true; o.receiveShadow = true; o.frustumCulled = false;
      o.material = o.material.clone();
      if (/joint/i.test(o.material.name)) {
        o.material.color.set(L.joint); o.material.metalness = 0.55; o.material.roughness = 0.3;
        o.material.emissive = new THREE.Color(L.glow); o.material.emissiveIntensity = 0.25;
      } else {
        o.material.color.set(L.body); o.material.metalness = 0.2; o.material.roughness = 0.3;
      }
      o.userData.agent = a.id;
    }
  });
  a.root.add(m);
  a.char.body.visible = false;
  const mixer = new THREE.AnimationMixer(m);
  const clip = (n) => gltf.animations.find((c) => c.name === n);
  const idle = mixer.clipAction(clip('idle')), walk = mixer.clipAction(clip('walk'));
  const ag = clip('agree').clone(); THREE.AnimationUtils.makeClipAdditive(ag);
  const agree = mixer.clipAction(ag); agree.setLoop(THREE.LoopOnce, 1);
  idle.play(); walk.play(); walk.setEffectiveWeight(0);
  idle.time = rnd() * 3;
  let head = null; m.traverse((o) => { if (o.isBone && /Head$/.test(o.name)) head = o; });
  a.model = { m, mixer, idle, walk, agree, head, w: 0, think: 0 };
}
function loadModels() {
  if (!window.__XBOT_B64) return;
  try {
    const bin = atob(window.__XBOT_B64);
    const buf = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) buf[i] = bin.charCodeAt(i);
    new GLTFLoader().parse(buf.buffer, '', (gltf) => { for (const a of agents) attachModel(a, gltf); }, (e) => console.error(e));
  } catch (e) { console.error(e); }
}

/* ---------------- sim clock / async helpers ---------------- */
let simT = 0, speed = 1, paused = false, gen = 0, realT = 0;
let pending = [];
const Reset = 'reset';
function wait(s) { return new Promise((res, rej) => pending.push({ at: simT + s, res, rej })); }
let tweens = [];
function tween(dur, fn) { return new Promise((res, rej) => tweens.push({ t: 0, dur, fn, res, rej })); }
function walkTo(a, pts) {
  a.path = pts.map((p) => new V3(p[0], 0, p[1]));
  a.lookAt = null;
  return new Promise((res, rej) => { a.arrive = { res, rej }; });
}
function face(a, b) { a.lookAt = b; }

const clockBase = 10 * 60 + 25;
let dayOffset = 0;
function clockStr() { const m = Math.floor(clockBase + simT * 0.5); return `${String(Math.floor(m / 60) % 24).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`; }

/* ---------------- UI ---------------- */
const KIND = {
  idle: ['Idle', '#8a94a3'], watch: ['Watching', '#2fb36b'], think: ['Thinking', '#1aa3c4'], walk: ['Walking', '#2fb36b'],
  wait: ['Waiting', '#e09a1a'], busy: ['Working', '#3f7fe0'], talk: ['Talking', '#7c5ce0'], done: ['Done', '#2fb36b'],
};
const overlay = $('overlay');
for (const a of agents) {
  const el = document.createElement('div'); el.className = 'tag';
  el.innerHTML = `<div class="bubble" hidden></div><button type="button" class="name" aria-label="Open ${a.name}, ${a.role}"><span class="dot"></span><span class="nm">${a.name}</span><span class="rl">${a.role}</span></button>`;
  overlay.appendChild(el);
  el.querySelector('.name').addEventListener('click', () => openCard(a));
  a.tagEl = el; a.bubbleEl = el.querySelector('.bubble'); a.dotEl = el.querySelector('.dot');
}
const siteLabels = [
  ['Control room', new V3(-42, 6.2, 23)], ['Battery storage', new V3(-16.5, 4, 23)],
  ['Block A · INV-01 to 06', new V3(-30, 4, -44)], ['Block B · INV-07 to 12', new V3(30, 4, -44)],
].map(([t, p]) => { const el = document.createElement('div'); el.className = 'site'; el.textContent = t; overlay.appendChild(el); return { el, p }; });
const zoneEl = document.createElement('div'); zoneEl.className = 'zone'; zoneEl.hidden = true;
zoneEl.innerHTML = '<b>INV-09 · PV7–12</b><span></span>'; overlay.appendChild(zoneEl);
function setZone(text, tone) { zoneEl.hidden = false; zoneEl.querySelector('span').textContent = text; zoneEl.dataset.tone = tone; }

function setStatus(a, kind, task) {
  a.kind = kind; a.task = task;
  a.dotEl.style.background = KIND[kind][1];
  if (kind === 'think') a.bubble = { type: 'think' };
  else if (a.bubble && a.bubble.type === 'think') a.bubble = null;
  renderBubble(a);
  if (cardAgent === a) renderCard();
}
function say(a, text, dur = 3) { a.bubble = { type: 'say', text, until: simT + dur }; renderBubble(a); if (a.model) { a.model.agree.reset(); a.model.agree.play(); } }
function renderBubble(a) {
  const b = a.bubble, el = a.bubbleEl;
  if (!b) { el.hidden = true; return; }
  el.hidden = false;
  el.className = 'bubble ' + b.type;
  if (b.type === 'think') el.innerHTML = '<i></i><i></i><i></i>';
  else el.textContent = b.text;
  el.style.setProperty('--c', a.color);
}
function log(ids, kind, text, code = '', from = ids[0], to = null) {
  const e = { t: clockStr(), kind, text, code, from, to };
  for (const id of ids) AGENTS[id].trace.push(e);
  if (cardAgent && ids.includes(cardAgent.id)) renderCard();
  for (const id of ids) { const n = AGENTS[id].tagEl.querySelector('.name'); n.classList.remove('ping'); void n.offsetWidth; n.classList.add('ping'); }
}
function toast(text, tone = 'info') {
  const el = document.createElement('div'); el.className = 'toast'; el.dataset.tone = tone; el.textContent = text;
  $('toasts').appendChild(el);
  setTimeout(() => el.classList.add('out'), 4200);
  setTimeout(() => el.remove(), 4700);
}

/* character card */
let cardAgent = null;
const card = $('card');
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
function openCard(a) {
  cardAgent = a; focus = { agent: a, t: 0 }; homeAnim = null;
  card.classList.add('open'); card.setAttribute('aria-hidden', 'false');
  renderCard();
  $('cClose').focus({ preventScroll: true });
  $('hint').classList.add('gone');
}
function closeCard() {
  if (!cardAgent) return;
  cardAgent = null; focus = null; homeAnim = { t: 0 };
  card.classList.remove('open'); card.setAttribute('aria-hidden', 'true');
}
$('cClose').addEventListener('click', closeCard);
window.addEventListener('keydown', (e) => { if (e.key === 'Escape') closeCard(); });
function renderCard() {
  const a = cardAgent; if (!a) return;
  card.style.setProperty('--c', a.color);
  $('cAvatar').style.background = a.color;
  $('cAvatar').textContent = a.name[0];
  $('cName').textContent = a.name;
  $('cRole').textContent = a.role;
  $('cBlurb').textContent = a.blurb;
  const k = KIND[a.kind];
  $('cStatus').innerHTML = `<span class="pill" style="--p:${k[1]}"><span></span>${k[0]}</span><span class="task">${esc(a.task)}</span>`;
  $('cTools').innerHTML = a.tools.map((t) => `<code>${esc(t)}</code>`).join('');
  const list = $('cTrace');
  if (!a.trace.length) {
    list.innerHTML = `<p class="empty">Nothing to reason about yet. ${a.id === 'pe' ? 'A platform rule wakes me when a string stays below 0.85 of its own baseline for 30 minutes.' : 'I act when another agent hands me something.'}</p>`;
  } else {
    list.innerHTML = a.trace.map((e) => {
      const who = e.from !== a.id ? `<span class="from">from ${esc(AGENTS[e.from] ? AGENTS[e.from].name : e.from)}</span>` : (e.to ? `<span class="from">to ${esc(AGENTS[e.to].name)}</span>` : '');
      return `<li data-k="${e.kind}"><div class="meta"><time>${e.t}</time><b>${e.kind}</b>${who}</div><p>${esc(e.text)}</p>${e.code ? `<pre>${esc(e.code)}</pre>` : ''}</li>`;
    }).join('') + (a.kind === 'think' ? '<li class="live"><i></i><i></i><i></i> reasoning</li>' : '');
  }
  const sc = $('cScroll'); sc.scrollTop = sc.scrollHeight;
}

/* ---------------- HUD controls ---------------- */
$('play').addEventListener('click', () => {
  paused = !paused;
  $('play').setAttribute('aria-label', paused ? 'Play' : 'Pause');
  $('play').dataset.paused = paused ? '1' : '0';
});
document.querySelectorAll('[data-speed]').forEach((b) => b.addEventListener('click', () => {
  speed = +b.dataset.speed;
  document.querySelectorAll('[data-speed]').forEach((x) => x.setAttribute('aria-pressed', x === b ? 'true' : 'false'));
}));
let injectResolve = null;
$('inject').addEventListener('click', () => { if (injectResolve) injectResolve(); });
$('reset').addEventListener('click', resetAll);

/* ---------------- scenario ---------------- */
function setDirt(level) { for (const d of dirtySet) if (!d.cleaned) d.dirt = level * d.w; }
function updatePanelColors(dt) {
  const c = new THREE.Color();
  for (const d of dirtySet) {
    d.flash = Math.max(0, d.flash - dt * 0.5);
    c.copy(CLEAN).lerp(DUST, d.dirt * 0.88).lerp(FLASH, d.flash * 0.7);
    panels.setColorAt(d.idx, c);
  }
  panels.instanceColor.needsUpdate = true;
}
let dirtLevel = 0;

async function scenario() {
  const g = gen;
  try {
    setStatus(AGENTS.mgr, 'idle', 'Reviewing the morning summary');
    setStatus(AGENTS.pe, 'watch', 'Watching 12 inverters · 216 strings');
    setStatus(AGENTS.ops, 'idle', 'Drone D-02 docked · robot R-09 parked');
    await Promise.race([wait(10), new Promise((r) => { injectResolve = r; })]);
    injectResolve = null; $('inject').disabled = true;
    const pe = AGENTS.pe, ops = AGENTS.ops, mgr = AGENTS.mgr;

    /* 1. detect */
    dayOffset = 3;
    toast('Dry spell: dust builds up on INV-09 PV7–12 over 3 days (compressed)', 'warn');
    await tween(5, (k) => { dirtLevel = k; setDirt(k); });
    zone.visible = true; inv(9).userData.led.material.color.set(0xf5a623);
    setZone('0.80 of own baseline · cause unknown', 'warn');
    toast('anomaly.detected · INV-09 PV7–12 below 0.85 of baseline for 30 min · INC-0142 opened', 'warn');
    log(['pe'], 'TRIGGER', 'Woken by anomaly.detected: INV-09 PV7–PV12 have been below 0.85 of their own 7-day baseline for 30 min. Incident INC-0142 assigned to me. No alarm from the inverter.', '', 'pe');

    /* 2. remote diagnosis */
    setStatus(pe, 'think', 'Diagnosing INC-0142');
    await wait(1.6);
    log(['pe'], 'THOUGHT', 'Six strings low on one inverter, the inverter itself reports no fault. First rule out irradiance and curtailment.');
    await wait(1.4);
    log(['pe'], 'ACTION', 'Read the strings and the weather station.', 'get_inverter_strings(inverter_id: "INV-09")\nget_device_realtime(device_id: "EMI-01")');
    await wait(1.6);
    log(['pe'], 'OBSERVATION', 'PV7–12 at 0.80, PV1–6 at 0.99. Irradiance 590 W/m², inverter grid-connected, not limited. Voltage normal, only current is down.', 'INV-09.PV07  baseline_ratio 0.80  status low\nINV-09.PV01  baseline_ratio 0.99  status normal\nEMI-01       irradiance_w_m2 590');
    await wait(1.6);
    log(['pe'], 'ACTION', 'Look at the last four days.', 'query_history(ids: "INV-09.PV07..PV12",\n  metrics: "baseline_ratio", range: last 4 days,\n  window: "10:00-15:00", interval: "1d")');
    await wait(1.8);
    log(['pe'], 'OBSERVATION', 'Daily median 0.96 → 0.91 → 0.85 → 0.80. A steady slide since the dry spell began, no sudden step.');
    await wait(1.4);
    log(['pe'], 'ACTION', 'Size the loss.', 'estimate_loss(targets: PV07..PV12, method: "peer_median")\n→ yesterday 61 kWh · today on pace for ~86 kWh');
    await wait(1.8);
    log(['pe'], 'THOUGHT', 'Gradual, one block, current only: soiling most likely (0.7), shading possible (0.2). Data cannot tell them apart. I need eyes on the array, not a cleaning yet.');
    log(['pe'], 'ACTION', 'Record the hypotheses on the incident.', 'update_incident(INC-0142, status: "investigating",\n  hypotheses: [soiling 0.7, shading 0.2],\n  est_loss_kwh: 61)');
    setZone('0.80 · soiling or shading?', 'warn');

    setStatus(pe, 'walk', 'Heading to Field Ops');
    say(pe, 'Need eyes on INV-09', 2.5);
    await walkTo(pe, [[-27, 15], [29, 15], [30.2, 25.6]]);
    face(pe, ops); face(ops, pe);
    setStatus(pe, 'talk', 'Handing over an inspection request');
    setStatus(ops, 'talk', 'Receiving a request from Wei Jie');
    log(['pe', 'ops'], 'HANDOFF', 'Inspection request for INV-09 / PV7–12.', 'handoff(INC-0142, to: "ops",\n  type: "inspection_request",\n  summary: "PV7-12 at 0.80 of baseline, sliding\n   for 4 days. Soiling or shading? Need a look.")', 'pe', 'ops');
    say(pe, 'PV7–12 on INV-09 keep sliding. Soiling or shading, can you take a look?', 3.4);
    await wait(3.4);
    setStatus(pe, 'walk', 'Back to the desk');
    face(pe, null);
    const peBack = walkTo(pe, [[30.2, 15], [-27, 15], [-27, 30.5]]);

    /* 3. plan the flight */
    setStatus(ops, 'think', 'Planning an inspection flight');
    await wait(1.4);
    log(['ops'], 'ACTION', 'Which drone, and can it fly now?', 'list_assets(type: "drone")\n→ D-01 available 64% · D-02 available 86%\nget_weather_forecast(hours: 6)\n→ rain 8% each hour, cloud 0.2–0.3');
    await wait(1.6);
    log(['ops'], 'THOUGHT', 'D-02 has the battery for a full pass. Dry and calm, so fly now. Inspection needs no approval.');
    log(['ops'], 'ACTION', 'Send the drone.', 'create_task(type: "drone_inspection",\n  targets: INV-09.PV07..PV12, asset_id: "D-02",\n  incident_id: "INC-0142")\n→ T-0231 in_progress · eta 6 min');
    say(ops, 'D-02, you are up. Six minutes.', 2.6);
    face(ops, null);
    setStatus(ops, 'wait', 'Waiting for D-02 to report');
    const fly = flyDrone();
    await peBack;
    pe.yawWant = pe.yaw;
    setStatus(pe, 'wait', 'Waiting for the field report');
    await fly;

    /* 4. drone reports */
    toast('task.completed · T-0231 drone inspection', 'info');
    setStatus(ops, 'think', 'Reading the inspection report');
    await wait(1.2);
    log(['ops'], 'OBSERVATION', 'D-02 report: even dust film across PV7–12, coverage 79%. No cracks, no hot spots, no shadow source.', 'get_task("T-0231")\n→ finding: "soiling", coverage: 0.79,\n  cracks: false, hotspots: 0', 'ops');
    setZone('0.80 · soiling confirmed', 'warn');

    /* 5. decide whether to clean */
    await wait(1.6);
    log(['ops'], 'THOUGHT', 'Soiling confirmed. Will rain wash it off? Forecast stays dry for 6 hours and the dry spell is not over, so waiting only adds loss. Is R-09 free?');
    await wait(1.4);
    log(['ops'], 'ACTION', 'Check the robot, then book the cleaning.', 'list_assets(type: "cleaning_robot")\n→ R-09 available 90% · assigned INV-09\ncreate_task(type: "robot_cleaning",\n  targets: INV-09.PV07..PV12, asset_id: "R-09")\n→ T-0232 pending_approval · APR-0031 · cost RM300');
    log(['ops'], 'DECISION', 'Clean now rather than wait for rain. Cleaning costs money, so it needs Aisyah\'s approval.');
    setStatus(ops, 'walk', 'Taking the cleaning request to Aisyah');
    say(ops, 'Soiling it is. Booking R-09.', 2.4);
    await walkTo(ops, [[35, 15], [-31, 15], [-32.2, 29.2]]);
    face(ops, mgr); face(mgr, ops);
    setStatus(ops, 'talk', 'Asking for approval');
    log(['ops', 'mgr'], 'HANDOFF', 'Approval needed: robot cleaning INV-09 / PV7–12.', 'approval.requested APR-0031\n  task T-0232 robot_cleaning\n  cost RM300 · loss ~RM19/day · payback ~16 days\n  evidence: drone T-0231 (soiling, 79%)', 'ops', 'mgr');
    say(ops, 'Drone shows dust on PV7–12, no rain coming. RM300 to clean. OK?', 3.6);
    await wait(3.6);

    /* 6. approve */
    setStatus(mgr, 'think', 'Weighing cost against loss');
    await wait(1.4);
    log(['mgr'], 'ACTION', 'Read the request and the evidence.', 'list_approvals(status: "pending")\nget_incident("INC-0142")');
    await wait(1.6);
    log(['mgr'], 'THOUGHT', 'RM300 pays back in about 16 days, and the loss grows every dry day. Evidence is a drone image, not a guess. Approve.');
    log(['mgr'], 'DECISION', 'Approved APR-0031.', 'decide_approval("APR-0031", decision: "approve",\n  comment: "Dry spell, clean now")');
    setStatus(mgr, 'done', 'Approved APR-0031');
    say(mgr, 'Approved. Go ahead.', 2.6);
    await wait(2.6);

    /* 7. clean */
    face(ops, null); face(mgr, null);
    setStatus(mgr, 'idle', 'Reviewing the morning summary');
    setStatus(ops, 'busy', 'R-09 cleaning PV7–12');
    log(['ops'], 'OBSERVATION', 'Platform released T-0232 to R-09. Cleaning six strings, about 13 min.');
    setZone('cleaning in progress', 'info');
    const opsBack = walkTo(ops, [[-31, 15], [35, 15], [35, 27]]);
    await robotClean();
    await opsBack;
    ops.yawWant = ops.yaw;
    toast('task.completed · T-0232 robot cleaning', 'info');
    log(['ops', 'pe'], 'HANDOFF', 'Cleaning done on PV7–12. Please verify.', 'get_task("T-0232") → completed, cleaned: true\nhandoff(INC-0142, to: "pe", type: "report")', 'ops', 'pe');
    setStatus(ops, 'idle', 'Robot R-09 parked');

    /* 8. verify and close */
    setStatus(pe, 'think', 'Waiting for the next data point');
    await wait(2.2);
    log(['pe'], 'ACTION', 'Check the strings after the next 5-minute poll.', 'get_inverter_strings(inverter_id: "INV-09")\n→ PV07..PV12 baseline_ratio 1.02–1.04 · normal');
    zoneLineMat.color.set(0x2fb36b); zoneFillMat.color.set(0x2fb36b); inv(9).userData.led.material.color.set(0x35d07f);
    setZone('1.03 of baseline · recovered', 'ok');
    await wait(1.4);
    log(['pe', 'mgr'], 'RESULT', 'PV7–12 recovered, slightly above baseline because the baseline itself was dusty. INC-0142 resolved.', 'update_incident(INC-0142, status: "resolved",\n  root_cause: soiling, evidence: T-0231)\ndetect 30 min of data · field confirm 6 min · fixed 13 min', 'pe');
    toast('INC-0142 resolved · soiling · cleaned and verified', 'ok');
    setStatus(pe, 'watch', 'Watching 12 inverters · 216 strings');
    await wait(5);
    zone.visible = false; zoneEl.hidden = true;
  } catch (e) {
    if (e !== Reset) console.error(e);
  }
}

async function flyDrone() {
  droneSpin = 1;
  const p0 = drone.position.clone();
  await tween(1.6, (k) => drone.position.set(p0.x, p0.y + ease(k) * 12, p0.z));
  const a = drone.position.clone(), b = new V3(48, 10, rowZ(2) + 1);
  drone.rotation.y = Math.atan2(b.x - a.x, b.z - a.z);
  await tween(3.4, (k) => { drone.position.lerpVectors(a, b, ease(k)); drone.rotation.x = Math.sin(k * Math.PI) * 0.25; });
  drone.rotation.set(0, -Math.PI / 2, 0);
  beam.visible = true;
  await tween(5, (k) => { drone.position.set(48 - 18 * k, 10 + Math.sin(k * 12) * 0.15, rowZ(2) + 1); });
  beam.visible = false;
  const c = drone.position.clone(), d = new V3(PAD.x, 12.6, PAD.z);
  drone.rotation.y = Math.atan2(d.x - c.x, d.z - c.z);
  await tween(3.4, (k) => { drone.position.lerpVectors(c, d, ease(k)); drone.rotation.x = Math.sin(k * Math.PI) * 0.25; });
  drone.rotation.set(0, 0, 0);
  await tween(1.6, (k) => drone.position.set(PAD.x, 12.6 - ease(k) * 12, PAD.z));
  droneSpin = 0;
}
async function robotClean() {
  const x1 = 29.6;
  await tween(7, (k) => {
    robot.position.x = ROBOT_PARK - (ROBOT_PARK - x1) * k;
    for (const d of dirtySet) if (!d.cleaned && d.x > robot.position.x) { d.cleaned = true; d.dirt = 0; d.flash = 1; }
  });
  await tween(2.4, (k) => { robot.position.x = x1 + (ROBOT_PARK - x1) * ease(k); });
}

function resetAll() {
  gen++;
  for (const p of pending) p.rej(Reset);
  for (const t of tweens) t.rej(Reset);
  pending = []; tweens = [];
  for (const a of agents) {
    if (a.arrive) a.arrive.rej(Reset);
    a.arrive = null; a.path = []; a.trace = []; a.bubble = null; a.lookAt = null;
    a.root.position.copy(a.home); a.yawNow = a.yawWant = a.yaw; renderBubble(a);
  }
  for (const d of dirtySet) { d.dirt = 0; d.flash = 0; d.cleaned = false; }
  dirtLevel = 0; simT = 0; dayOffset = 0;
  zone.visible = false; zoneEl.hidden = true;
  zoneLineMat.color.set(0xf5a623); zoneFillMat.color.set(0xf5a623);
  inv(9).userData.led.material.color.set(0x35d07f);
  drone.position.set(PAD.x, 0.6, PAD.z); drone.rotation.set(0, 0, 0); droneSpin = 0; beam.visible = false;
  robot.position.x = ROBOT_PARK;
  $('inject').disabled = false;
  $('toasts').innerHTML = '';
  scenario();
  if (cardAgent) renderCard();
}

/* ---------------- picking ---------------- */
const ray = new THREE.Raycaster();
const ndc = new THREE.Vector2();
let down = null, hoverId = null;
function pick(e) {
  const r = canvas.getBoundingClientRect();
  ndc.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
  ray.setFromCamera(ndc, camera);
  const h = ray.intersectObjects(pickables, false);
  return h.length ? AGENTS[h[0].object.userData.agent] : null;
}
canvas.addEventListener('pointerdown', (e) => { down = [e.clientX, e.clientY]; });
canvas.addEventListener('pointerup', (e) => {
  if (!down) return;
  const moved = Math.hypot(e.clientX - down[0], e.clientY - down[1]); down = null;
  if (moved > 6) return;
  const a = pick(e);
  if (a) openCard(a); else closeCard();
});
canvas.addEventListener('pointermove', (e) => {
  const a = pick(e); hoverId = a ? a.id : null;
  canvas.style.cursor = a ? 'pointer' : '';
});
controls.addEventListener('start', () => { homeAnim = null; intro = null; });

/* ---------------- camera focus ---------------- */
let focus = null, homeAnim = null, viewOff = 0;
const introFrom = new THREE.Spherical().setFromVector3(new V3(160, 140, 170));
const introTo = new THREE.Spherical().setFromVector3(HOME_P.clone().sub(HOME_T));
let intro = { t: 0 };
camera.position.setFromSpherical(introFrom).add(HOME_T);
function updateCamera(rdt) {
  if (intro) {
    intro.t += rdt;
    const k = ease(Math.min(1, intro.t / 4.2));
    const sph = new THREE.Spherical(
      introFrom.radius + (introTo.radius - introFrom.radius) * k,
      introFrom.phi + (introTo.phi - introFrom.phi) * k,
      introFrom.theta + angDiff(introFrom.theta, introTo.theta) * k);
    controls.target.copy(HOME_T);
    camera.position.setFromSpherical(sph).add(HOME_T);
    if (k >= 1) intro = null;
  }
  if (focus) {
    intro = null;
    focus.t += rdt;
    const want = focus.agent.root.position.clone().add(new V3(0, 1.5, 0));
    const delta = want.sub(controls.target).multiplyScalar(1 - Math.exp(-rdt * 5));
    controls.target.add(delta); camera.position.add(delta);
    if (focus.t < 1.6) {
      const dir = camera.position.clone().sub(controls.target);
      const len = dir.length();
      dir.setLength(len + (9 - len) * (1 - Math.exp(-rdt * 3.5)));
      camera.position.copy(controls.target).add(dir);
    }
  } else if (homeAnim) {
    homeAnim.t += rdt;
    const k = 1 - Math.exp(-rdt * 3);
    controls.target.lerp(HOME_T, k); camera.position.lerp(HOME_P, k);
    if (homeAnim.t > 2.2) homeAnim = null;
  }
  const wide = window.innerWidth > 760;
  const want = cardAgent && wide ? Math.min(220, card.offsetWidth / 2 + 12) : 0;
  viewOff += (want - viewOff) * (1 - Math.exp(-rdt * 6));
  const w = window.innerWidth, h = window.innerHeight;
  if (viewOff > 0.5) camera.setViewOffset(w, h, viewOff, 0, w, h); else if (camera.view) camera.clearViewOffset();
}

/* ---------------- post-processing ---------------- */
const composer = new EffectComposer(renderer, new THREE.WebGLRenderTarget(1, 1, { type: THREE.HalfFloatType, samples: 4 }));
composer.setPixelRatio(PR);
composer.setSize(window.innerWidth, window.innerHeight);
composer.addPass(new RenderPass(scene, camera));
const gtao = new GTAOPass(scene, camera, window.innerWidth, window.innerHeight);
gtao.blendIntensity = 0.85;
gtao.updateGtaoMaterial({ radius: 1.2, distanceExponent: 1.3, thickness: 1.0, scale: 1, samples: 16 });
composer.addPass(gtao);
const bloom = new UnrealBloomPass(new THREE.Vector2(window.innerWidth, window.innerHeight), 0.22, 0.5, 0.94);
bloom.enabled = false;
const TiltShader = {
  uniforms: { tDiffuse: { value: null }, dir: { value: new THREE.Vector2() }, amount: { value: 2.4 } },
  vertexShader: 'varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }',
  fragmentShader: `uniform sampler2D tDiffuse; uniform vec2 dir; uniform float amount; varying vec2 vUv;
    void main(){
      float b = smoothstep(0.6, 1.0, vUv.y) + 0.55 * smoothstep(0.1, 0.0, vUv.y);
      vec2 o = dir * b * amount;
      vec4 c = texture2D(tDiffuse, vUv) * 0.2270270;
      c += (texture2D(tDiffuse, vUv + o * 1.3846) + texture2D(tDiffuse, vUv - o * 1.3846)) * 0.3162162;
      c += (texture2D(tDiffuse, vUv + o * 3.2308) + texture2D(tDiffuse, vUv - o * 3.2308)) * 0.0702703;
      gl_FragColor = c;
    }`,
};
const tiltH = new ShaderPass(TiltShader), tiltV = new ShaderPass(TiltShader);

const bokeh = new BokehPass(scene, camera, { focus: 30, aperture: 0.0001, maxblur: 0.007 });
bokeh.enabled = false;
composer.addPass(bokeh);
composer.addPass(new OutputPass());
const vignette = new ShaderPass({
  uniforms: { tDiffuse: { value: null }, uTime: { value: 0 } },
  vertexShader: TiltShader.vertexShader,
  fragmentShader: `uniform sampler2D tDiffuse; uniform float uTime; varying vec2 vUv;
    void main(){ vec2 d = vUv - 0.5; vec2 off = d * 0.0035 * length(d);
      vec4 c = vec4(texture2D(tDiffuse, vUv + off).r, texture2D(tDiffuse, vUv).g, texture2D(tDiffuse, vUv - off).b, 1.0); float v = smoothstep(0.85, 0.25, length(d * vec2(1.0, 1.15)));
      c.rgb *= mix(0.82, 1.0, v); float l = dot(c.rgb, vec3(0.299, 0.587, 0.114)); c.rgb = mix(c.rgb, vec3(l), 0.08); c.rgb *= mix(vec3(0.96, 0.99, 1.04), vec3(1.04, 1.0, 0.95), smoothstep(0.15, 0.75, l)); c.rgb = (c.rgb - 0.5) * 1.07 + 0.5; float gr = fract(sin(dot(vUv * 1000.0 + fract(uTime) * 91.7, vec2(12.9898, 78.233))) * 43758.5453); c.rgb += (gr - 0.5) * 0.022; gl_FragColor = c; }`,
});
composer.addPass(vignette);
function sizeTilt() { const w = window.innerWidth * PR, h = window.innerHeight * PR; tiltH.uniforms.dir.value.set(1 / w, 0); tiltV.uniforms.dir.value.set(0, 1 / h); }
sizeTilt();
let perfFrames = 0, perfT = 0, perfDone = FORCE_HQ, LOWQ = false;
function adaptQuality(rdt) {
  if (perfDone) return;
  perfFrames++;
  if (perfFrames > 30) perfT += rdt;
  if (perfFrames === 150) {
    perfDone = true;
    const avg = perfT / 120;
    if (avg > 0.03) { gtao.enabled = false; LOWQ = true; if (GRASS) GRASS.count = 20000; }
    if (avg > 0.045) { bloom.enabled = false; PR = 1; renderer.setPixelRatio(1); composer.setPixelRatio(1); composer.setSize(window.innerWidth, window.innerHeight); sizeTilt(); }
  }
}

/* ---------------- per-frame ---------------- */
const tmp = new V3();
function angDiff(a, b) { let d = b - a; while (d > Math.PI) d -= Math.PI * 2; while (d < -Math.PI) d += Math.PI * 2; return d; }
function updateAgent(a, dt) {
  const c = a.char;
  let walking = false;
  if (a.path.length) {
    walking = true;
    const t = a.path[0];
    tmp.subVectors(t, a.root.position); tmp.y = 0;
    const dist = tmp.length(), step = a.speed * dt;
    if (dist > 0.001) a.yawWant = Math.atan2(tmp.x, tmp.z);
    if (dist <= step) { a.root.position.copy(t); a.path.shift(); if (!a.path.length && a.arrive) { const r = a.arrive; a.arrive = null; r.res(); } }
    else a.root.position.addScaledVector(tmp.normalize(), step);
  } else if (a.lookAt) {
    tmp.subVectors(a.lookAt.root.position, a.root.position);
    a.yawWant = Math.atan2(tmp.x, tmp.z);
  }
  a.yawNow += angDiff(a.yawNow, a.yawWant) * (1 - Math.exp(-dt * 9));
  a.root.rotation.y = a.yawNow;

  const T = simT;
  if (walking) a.phase += dt * 8.5;
  const sw = walking ? Math.sin(a.phase) : 0;
  const lerp = (o, v, k) => o + (v - o) * k;
  const kk = 1 - Math.exp(-dt * 12);
  c.legs[0].rotation.x = lerp(c.legs[0].rotation.x, -sw * 0.5, kk);
  c.legs[1].rotation.x = lerp(c.legs[1].rotation.x, sw * 0.5, kk);
  c.knees[0].rotation.x = lerp(c.knees[0].rotation.x, walking ? Math.max(0, Math.sin(a.phase - 1.3)) * 0.95 + 0.05 : 0.02, kk);
  c.knees[1].rotation.x = lerp(c.knees[1].rotation.x, walking ? Math.max(0, Math.sin(a.phase - 1.3 + Math.PI)) * 0.95 + 0.05 : 0.02, kk);
  const thinking = a.kind === 'think';
  for (let i = 0; i < 2; i++) {
    const hold = i === 0 ? a.holdL : a.holdR;
    const arm = c.arms[i], el = c.elbows[i], s = i === 0 ? -1 : 1;
    let rx, rz, ex;
    if (hold) { rx = hold[0] + (walking ? (i ? -sw : sw) * 0.06 : 0); rz = hold[1]; ex = hold[2] + (thinking && a.id === 'pe' ? Math.sin(T * 20 + i * 2) * 0.06 : 0); }
    else if (thinking) { rx = -0.55; rz = -s * 0.32; ex = -2.35; }
    else { rx = (i ? -sw : sw) * 0.42; rz = s * 0.07; ex = walking ? -0.35 : -0.12; }
    arm.rotation.x = lerp(arm.rotation.x, rx, kk);
    arm.rotation.z = lerp(arm.rotation.z, rz, kk);
    el.rotation.x = lerp(el.rotation.x, ex, kk);
  }
  c.body.position.y = walking ? Math.abs(Math.cos(a.phase)) * 0.035 : Math.sin(T * 1.6 + a.home.x) * 0.004;
  if (a.model) {
    const md = a.model, k2 = 1 - Math.exp(-dt * 6);
    md.w += ((walking ? 1 : 0) - md.w) * k2;
    md.think += ((thinking ? 1 : 0) - md.think) * k2;
    md.walk.setEffectiveWeight(md.w); md.idle.setEffectiveWeight(1 - md.w);
    md.walk.timeScale = a.speed / 1.95;
    md.mixer.update(dt);
    if (md.head) { md.head.rotation.x += md.think * 0.32; md.head.rotation.z += md.think * 0.14; }
  }
  c.head.rotation.z = lerp(c.head.rotation.z, thinking ? 0.1 : Math.sin(T * 0.5 + a.home.x) * 0.03, kk);
  c.head.rotation.x = lerp(c.head.rotation.x, thinking ? (a.cfg.prop === 'tablet' ? -0.1 : 0.3) : (a.cfg.prop === 'tablet' ? 0.2 : 0.05), kk);
  if (c.prop && c.prop.userData.screen) {
    const on = thinking || a.kind === 'busy';
    c.prop.userData.screen.material.color.setHSL(on ? (a.id === 'pe' ? 0.52 : a.id === 'ops' ? 0.11 : 0.72) : 0.6, on ? 0.9 : 0.15, on ? 0.6 + Math.sin(T * 6) * 0.1 : 0.4);
  }
  // blink
  if (T > a.nextBlink) { a.nextBlink = T + 2.5 + rnd() * 3; a.blinkUntil = T + 0.13; }
  const eyeY = a.blinkUntil && T < a.blinkUntil ? 0.12 : 1.15;
  for (const e of c.eyes) e.scale.y = eyeY;
  // ring
  const sel = cardAgent === a, hov = hoverId === a.id;
  c.ring.material.opacity = lerp(c.ring.material.opacity, sel ? 0.7 + Math.sin(realT * 4) * 0.2 : hov ? 0.45 : 0, 0.2);
  // speech expiry
  if (a.bubble && a.bubble.type === 'say' && simT > a.bubble.until) { a.bubble = a.kind === 'think' ? { type: 'think' } : null; renderBubble(a); }
}

const proj = new V3();
function place(el, p, dy = 0) {
  proj.copy(p).project(camera);
  if (proj.z > 1) { el.style.visibility = 'hidden'; return; }
  el.style.visibility = '';
  const x = (proj.x * 0.5 + 0.5) * window.innerWidth;
  const y = (-proj.y * 0.5 + 0.5) * window.innerHeight + dy;
  const hw = el.offsetWidth / 2;
  const cx = Math.max(hw + 8, Math.min(window.innerWidth - hw - 8, x));
  el._x = cx; el._y = y; el._w = el.offsetWidth; el._h = el.offsetHeight;
  el.style.transform = `translate(${cx.toFixed(1)}px, ${y.toFixed(1)}px) translate(-50%, -100%)`;
}
function declutter() {
  const tags = agents.map((a) => a.tagEl).filter((e) => e.style.visibility !== 'hidden').sort((p, q) => q._y - p._y);
  for (let i = 0; i < tags.length; i++) {
    for (let j = 0; j < i; j++) {
      const a = tags[i], b = tags[j];
      const ox = Math.abs(a._x - b._x) < (a._w + b._w) / 2 + 4;
      const oy = a._y > b._y - b._h - 4 && a._y - a._h < b._y;
      if (ox && oy) { a._y = b._y - b._h - 6; a.style.transform = `translate(${a._x.toFixed(1)}px, ${a._y.toFixed(1)}px) translate(-50%, -100%)`; }
    }
  }
}
let lastClock = '', lastKw = '';
let lastNow = performance.now();
function frame() {
  const now = performance.now(); const rdt = Math.min((now - lastNow) / 1000, 0.05); lastNow = now;
  realT += rdt;
  const dt = paused ? 0 : rdt * speed;
  simT += dt;
  if (dt > 0) {
    const due = pending.filter((p) => p.at <= simT);
    if (due.length) { pending = pending.filter((p) => p.at > simT); due.forEach((p) => p.res()); }
    for (const t of tweens.slice()) {
      t.t += dt; const k = Math.min(1, t.t / t.dur); t.fn(k);
      if (k >= 1) { tweens.splice(tweens.indexOf(t), 1); t.res(); }
    }
  }
  for (const a of agents) updateAgent(a, dt);
  updatePanelColors(dt);
  for (const r of rotors) r.rotation.y += rdt * (droneSpin ? 40 : 0) * (paused ? 0 : 1);
  if (beam.visible) { beam.position.set(drone.position.x, drone.position.y - 4.6, drone.position.z); }
  robot.userData.brush.rotation.y += dt * 12;
  drone.userData.led.material.color.setHex(droneSpin && Math.sin(realT * 10) > 0 ? 0xff5a4a : 0x36e08a);
  for (const cl of clouds) { cl.position.x += rdt * cl.userData.v; if (cl.position.x > 220) cl.position.x = -220; }
  if (zone.visible) zoneLineMat.opacity = 0.55 + Math.sin(realT * 4) * 0.45;

  updateCamera(rdt);
  controls.update();
  WIND.value = realT;
  vignette.uniforms.uTime.value = realT;
  bokeh.enabled = !!cardAgent && !LOWQ;
  if (bokeh.enabled) bokeh.uniforms.focus.value = camera.position.distanceTo(tmp.copy(cardAgent.root.position).setY(1.4));
  const tiltWant = cardAgent ? 0.7 : 1.7;
  tiltH.uniforms.amount.value += (tiltWant - tiltH.uniforms.amount.value) * 0.05;
  tiltV.uniforms.amount.value = tiltH.uniforms.amount.value;
  if (window.__raw) renderer.render(scene, camera); else composer.render(rdt);
  adaptQuality(rdt);

  for (const a of agents) place(a.tagEl, tmp.copy(a.root.position).add(new V3(0, 3.3, 0)));
  declutter();
  for (const s of siteLabels) place(s.el, s.p);
  if (!zoneEl.hidden) place(zoneEl, tmp.set(57, 1.5, ZONE_C.z + 2));
  const cs = `Day ${1 + dayOffset} · ${clockStr()}`;
  if (cs !== lastClock) { $('clock').textContent = cs; lastClock = cs; }
  let loss = 0; for (const d of dirtySet) loss += d.dirt;
  const kw = Math.round(1846 - loss * 0.42 + Math.sin(realT * 0.7) * 2).toLocaleString('en-US') + ' kW';
  if (kw !== lastKw) { $('kw').textContent = kw; lastKw = kw; }
  requestAnimationFrame(frame);
}

window.addEventListener('resize', () => {
  camera.aspect = window.innerWidth / window.innerHeight;
  camera.updateProjectionMatrix();
  renderer.setSize(window.innerWidth, window.innerHeight);
  composer.setSize(window.innerWidth, window.innerHeight);
  bloom.setSize(window.innerWidth, window.innerHeight);
  sizeTilt();
});

for (const a of agents) { a.root.position.copy(a.home); a.root.rotation.y = a.yaw; }
setTimeout(() => $('hint').classList.add('gone'), 9000);
loadModels();
scenario();
frame();
window.__vsf = { sun, bokeh, get grass() { return GRASS; }, skipIntro: () => { intro = { t: 99 }; }, gtao, bloom, tiltH, tiltV, vignette, renderer, openCard, AGENTS, get simT() { return simT; }, setSpeed: (s) => { speed = s; } };

// three.js sahnesi: parçalar, yay boruları, zemin, ışık, kamera, seçim/vurgu, işaretçiler.
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/OrbitControls.js';
import { STLLoader } from 'three/addons/STLLoader.js';
import { RoomEnvironment } from 'three/addons/RoomEnvironment.js';
import { toCreasedNormals } from 'three/addons/BufferGeometryUtils.js';
import { olay, durum, yayMi } from './ortak.js';

const VURGU = new THREE.Color('#2563eb');
const MOTOR_RENK = new THREE.Color('#7c3aed');
const KUVVET_RENK = new THREE.Color('#e11d48');
const KENAR_RENK = new THREE.Color('#1f2937');
const SIFIR = new THREE.Color(0, 0, 0);

/** Kaydedilmiş karede bir gövdenin pozu ([x,y,z,qw,qx,qy,qz] ofseti) ya da -1. */
export function govdeOfset(kare, id) {
  if (!kare) return -1;
  const i = kare.sira.get(id);
  if (i === undefined) return -1;
  const o = i * 7;
  if (o + 7 > kare.b.length || Number.isNaN(kare.b[o])) return -1;
  return o;
}

// ---------------------------------------------------------------- yay borusu
/** Nokta dizisi boyunca, her karede yeniden kurulan pürüzsüz boru (tamponlar yeniden kullanılır). */
export class Boru {
  constructor(malzeme, kesit = 12) {
    this.R = kesit;
    this.kapasite = 0;
    this.geo = new THREE.BufferGeometry();
    this.mesh = new THREE.Mesh(this.geo, malzeme);
    this.mesh.castShadow = true;
    this.mesh.frustumCulled = false;
    this.ara = new Float32Array(0);
    this.kos = new Float32Array(this.R);
    this.sin = new Float32Array(this.R);
    for (let k = 0; k < this.R; k++) {
      this.kos[k] = Math.cos((2 * Math.PI * k) / this.R);
      this.sin[k] = Math.sin((2 * Math.PI * k) / this.R);
    }
  }

  _kapasite(n) {
    if (n <= this.kapasite) return;
    const kap = Math.ceil(n * 1.5);
    const R = this.R;
    this.poz = new Float32Array(kap * R * 3);
    this.nor = new Float32Array(kap * R * 3);
    const idx = new Uint32Array((kap - 1) * R * 6);
    let j = 0;
    for (let i = 0; i < kap - 1; i++) {
      for (let k = 0; k < R; k++) {
        const a = i * R + k, b = i * R + ((k + 1) % R), c = a + R, d = b + R;
        idx[j++] = a; idx[j++] = c; idx[j++] = b;
        idx[j++] = b; idx[j++] = c; idx[j++] = d;
      }
    }
    this.geo.setAttribute('position', new THREE.BufferAttribute(this.poz, 3).setUsage(THREE.DynamicDrawUsage));
    this.geo.setAttribute('normal', new THREE.BufferAttribute(this.nor, 3).setUsage(THREE.DynamicDrawUsage));
    this.geo.setIndex(new THREE.BufferAttribute(idx, 1));
    this.kapasite = kap;
  }

  /** Az noktalı yolu Catmull-Rom ile sıklaştırır. */
  _sik(p) {
    const n = p.length / 3;
    if (n >= 120 || n < 2) return p;
    const f = Math.ceil(160 / n);
    const m = (n - 1) * f + 1;
    if (this.ara.length < m * 3) this.ara = new Float32Array(m * 3);
    const o = this.ara;
    let j = 0;
    const P = (i, e) => p[Math.max(0, Math.min(n - 1, i)) * 3 + e];
    for (let i = 0; i < n - 1; i++) {
      for (let s = 0; s < f; s++) {
        const t = s / f, t2 = t * t, t3 = t2 * t;
        for (let e = 0; e < 3; e++) {
          const p0 = P(i - 1, e), p1 = P(i, e), p2 = P(i + 1, e), p3 = P(i + 2, e);
          o[j++] = 0.5 * (2 * p1 + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t2 + (-p0 + 3 * p1 - 3 * p2 + p3) * t3);
        }
      }
    }
    o[j++] = p[(n - 1) * 3]; o[j++] = p[(n - 1) * 3 + 1]; o[j++] = p[(n - 1) * 3 + 2];
    return o.subarray(0, j);
  }

  guncelle(noktalar, r) {
    const p = this._sik(noktalar);
    const n = p.length / 3;
    if (n < 2) { this.mesh.visible = false; return; }
    this._kapasite(n);
    const R = this.R, poz = this.poz, nor = this.nor, kos = this.kos, sin = this.sin;
    let nx = 0, ny = 0, nz = 0;
    let minx = Infinity, miny = Infinity, minz = Infinity, maxx = -Infinity, maxy = -Infinity, maxz = -Infinity;
    for (let i = 0; i < n; i++) {
      const a = Math.max(0, i - 1) * 3, b = Math.min(n - 1, i + 1) * 3;
      let tx = p[b] - p[a], ty = p[b + 1] - p[a + 1], tz = p[b + 2] - p[a + 2];
      const tl = Math.hypot(tx, ty, tz) || 1;
      tx /= tl; ty /= tl; tz /= tl;
      if (i === 0) {
        // t'ye dik başlangıç normali
        const ax = Math.abs(tx) < 0.9 ? 1 : 0, ay = ax ? 0 : 1;
        nx = ty * 0 - tz * ay; ny = tz * ax - tx * 0; nz = tx * ay - ty * ax;
      } else {
        const d = nx * tx + ny * ty + nz * tz; // paralel taşıma
        nx -= d * tx; ny -= d * ty; nz -= d * tz;
      }
      const nl = Math.hypot(nx, ny, nz) || 1;
      nx /= nl; ny /= nl; nz /= nl;
      const bx = ty * nz - tz * ny, by = tz * nx - tx * nz, bz = tx * ny - ty * nx;
      const cx = p[i * 3], cy = p[i * 3 + 1], cz = p[i * 3 + 2];
      if (cx < minx) minx = cx; if (cy < miny) miny = cy; if (cz < minz) minz = cz;
      if (cx > maxx) maxx = cx; if (cy > maxy) maxy = cy; if (cz > maxz) maxz = cz;
      for (let k = 0; k < R; k++) {
        const ex = kos[k] * nx + sin[k] * bx, ey = kos[k] * ny + sin[k] * by, ez = kos[k] * nz + sin[k] * bz;
        const o = (i * R + k) * 3;
        nor[o] = ex; nor[o + 1] = ey; nor[o + 2] = ez;
        poz[o] = cx + r * ex; poz[o + 1] = cy + r * ey; poz[o + 2] = cz + r * ez;
      }
    }
    const g = this.geo;
    g.attributes.position.needsUpdate = true;
    g.attributes.normal.needsUpdate = true;
    g.attributes.position.clearUpdateRanges?.();
    g.attributes.position.addUpdateRange?.(0, n * R * 3);
    g.attributes.normal.clearUpdateRanges?.();
    g.attributes.normal.addUpdateRange?.(0, n * R * 3);
    g.setDrawRange(0, (n - 1) * R * 6);
    if (!g.boundingSphere) g.boundingSphere = new THREE.Sphere();
    if (!g.boundingBox) g.boundingBox = new THREE.Box3();
    g.boundingBox.min.set(minx - r, miny - r, minz - r);
    g.boundingBox.max.set(maxx + r, maxy + r, maxz + r);
    g.boundingBox.getBoundingSphere(g.boundingSphere);
    this.mesh.visible = true;
  }

  dispose() { this.geo.dispose(); }
}

// ---------------------------------------------------------------- sahne
export class Sahne {
  constructor(kap) {
    this.kap = kap;
    this.parcalar = new Map(); // id -> { id, veri, grup, mesh, kenar, malzeme, boru, p0, q0, rol }
    this.nesil = 0;
    this.kirli = true;
    this.yukari = new THREE.Vector3(0, 1, 0);
    this.boyut = 0.2;
    this.merkez = new THREE.Vector3();
    this.vurgular = new Set();
    this.surucuGorsel = new Map();
    this.surucuYerel = new Map();
    this.yukleyici = new STLLoader();
    this.ray = new THREE.Raycaster();

    const r = (this.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true }));
    r.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    r.outputColorSpace = THREE.SRGBColorSpace;
    r.toneMapping = THREE.NeutralToneMapping;
    r.toneMappingExposure = 1.0;
    r.shadowMap.enabled = true;
    r.shadowMap.type = THREE.PCFSoftShadowMap;
    r.shadowMap.autoUpdate = false; // gölge yalnız ana çizimde güncellenir
    r.setClearColor(0x000000, 0);
    r.domElement.className = 'sahne-tuval';
    kap.prepend(r.domElement);

    const s = (this.scene = new THREE.Scene());
    const pmrem = new THREE.PMREMGenerator(r);
    s.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
    s.environmentIntensity = 0.55;
    pmrem.dispose();

    this.camera = new THREE.PerspectiveCamera(35, 1, 0.001, 100);
    this.camera.position.set(0.25, 0.2, 0.35);

    this.hemi = new THREE.HemisphereLight(0xffffff, 0xaab4c0, 0.75);
    s.add(this.hemi);
    const d = (this.isik = new THREE.DirectionalLight(0xffffff, 1.7));
    d.castShadow = true;
    d.shadow.mapSize.set(2048, 2048);
    d.shadow.bias = -0.0004;
    s.add(d, d.target);
    const dolgu = (this.dolgu = new THREE.DirectionalLight(0xdbe6ff, 0.45));
    s.add(dolgu, dolgu.target);

    this.zemin = new THREE.Group();
    s.add(this.zemin);
    this.modelGrup = new THREE.Group();
    s.add(this.modelGrup);
    this.isaretGrup = new THREE.Group(); // üstte çizilen yardımcılar (ölçü, sürükleme)
    this.isaretGrup.renderOrder = 10;
    s.add(this.isaretGrup);
    this.surucuGrup = new THREE.Group();
    s.add(this.surucuGrup);

    const c = (this.controls = new OrbitControls(this.camera, r.domElement));
    c.mouseButtons = { LEFT: THREE.MOUSE.ROTATE, MIDDLE: THREE.MOUSE.ROTATE, RIGHT: THREE.MOUSE.PAN };
    c.enableDamping = true;
    c.dampingFactor = 0.22;
    c.zoomToCursor = true;
    c.rotateSpeed = 0.9;
    c.addEventListener('change', () => { this.kirli = true; });

    this.bosluk = { sol: 0, alt: 0, hedefSol: 0, hedefAlt: 0 };
    this._konturKur();
    this._gizmoKur();
    new ResizeObserver(() => this._boyutla()).observe(kap);
    this._boyutla();
    this._dongu = this._dongu.bind(this);
    requestAnimationFrame(this._dongu);
  }

  // ------------------------------------------------------------ çizim döngüsü
  _boyutla() {
    const w = Math.max(1, this.kap.clientWidth), h = Math.max(1, this.kap.clientHeight);
    this.renderer.setSize(w, h, false);
    const b = this.renderer.getDrawingBufferSize(new THREE.Vector2());
    this.maske.setSize(b.x, b.y);
    this.konturMalzeme.uniforms.uAdim.value.set(2.2 / w, 2.2 / h);
    this.camera.aspect = w / h;
    this._projeksiyon();
    this.kirli = true;
  }

  /** Görünümün kapalı kenarları (px): araç paleti solda, grafik çekmecesi altta. */
  kenarBosluk(sol, alt) {
    this.bosluk.hedefSol = sol;
    this.bosluk.hedefAlt = alt;
    this.kirli = true;
  }

  /** Bakış merkezini boş alanın ortasına kaydırır; ölçek (piksel başına açı) korunur. */
  _projeksiyon() {
    const w = Math.max(1, this.kap.clientWidth), h = Math.max(1, this.kap.clientHeight);
    const b = this.bosluk;
    const cx = w / 2 + Math.min(b.sol, w * 0.25) / 2;
    const cy = h / 2 - Math.min(b.alt, h * 0.45) / 2;
    const FW = cx >= w / 2 ? 2 * cx : 2 * (w - cx);
    const FH = cy <= h / 2 ? 2 * (h - cy) : 2 * cy;
    const ox = cx >= w / 2 ? 0 : FW - w;
    const oy = cy <= h / 2 ? FH - h : 0;
    const temel = THREE.MathUtils.degToRad(35);
    this.camera.fov = THREE.MathUtils.radToDeg(2 * Math.atan(Math.tan(temel / 2) * (FH / h)));
    this.camera.aspect = FW / FH;
    if (Math.abs(FW - w) < 0.5 && Math.abs(FH - h) < 0.5) this.camera.clearViewOffset();
    else this.camera.setViewOffset(FW, FH, ox, oy, w, h);
    this.camera.updateProjectionMatrix();
  }

  _konturKur() {
    this.maske = new THREE.WebGLRenderTarget(1, 1, { depthBuffer: false });
    this.maskeSecili = new THREE.MeshBasicMaterial({ color: 0xff0000, side: THREE.DoubleSide });
    this.maskeUzerinde = new THREE.MeshBasicMaterial({ color: 0x00ff00, side: THREE.DoubleSide });
    this.konturMalzeme = new THREE.ShaderMaterial({
      uniforms: {
        tMaske: { value: this.maske.texture },
        uAdim: { value: new THREE.Vector2(0.002, 0.002) },
        uSecili: { value: new THREE.Color('#2563eb') },
        uUzerinde: { value: new THREE.Color('#60a5fa') },
      },
      vertexShader: 'varying vec2 vUv; void main() { vUv = uv; gl_Position = vec4(position.xy, 0.0, 1.0); }',
      fragmentShader: `
        uniform sampler2D tMaske; uniform vec2 uAdim; uniform vec3 uSecili; uniform vec3 uUzerinde; varying vec2 vUv;
        void main() {
          vec4 c = texture2D(tMaske, vUv);
          float s = 0.0, h = 0.0;
          for (int i = 0; i < 16; i++) {
            float a = float(i) * 0.39269908;
            vec2 o = vec2(cos(a), sin(a)) * uAdim;
            vec4 m1 = texture2D(tMaske, vUv + o);
            vec4 m2 = texture2D(tMaske, vUv + o * 0.5);
            s = max(s, max(m1.r, m2.r));
            h = max(h, max(m1.g, m2.g));
          }
          float ks = s * (1.0 - c.r);
          float kh = h * (1.0 - c.g) * (1.0 - c.r) * (1.0 - ks);
          if (ks + kh < 0.02) discard;
          gl_FragColor = vec4(ks >= kh ? uSecili : uUzerinde, ks >= kh ? ks : kh * 0.9);
          #include <colorspace_fragment>
        }`,
      transparent: true, depthTest: false, depthWrite: false,
    });
    this.konturSahne = new THREE.Scene();
    const dortgen = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), this.konturMalzeme);
    dortgen.frustumCulled = false;
    this.konturSahne.add(dortgen);
    this.konturKamera = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
    this.konturVar = false;
  }

  /** Vurgulu parçaların ekrandaki dikdörtgeni (CSS px, sol üst köken) ya da null (tüm ekran). */
  _konturDikdortgen(w, h) {
    const k = new THREE.Box3(), gecici = new THREE.Box3();
    for (const p of this.parcalar.values()) {
      if (!p.katman || !p.grup.visible) continue;
      if (p.mesh.visible && p.mesh.geometry.boundingBox) k.union(gecici.copy(p.mesh.geometry.boundingBox).applyMatrix4(p.mesh.matrixWorld));
      if (p.boru?.mesh.visible && p.boru.geo.boundingBox) k.union(p.boru.geo.boundingBox);
    }
    if (k.isEmpty()) return null;
    const v = new THREE.Vector3();
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (let i = 0; i < 8; i++) {
      v.set(i & 1 ? k.max.x : k.min.x, i & 2 ? k.max.y : k.min.y, i & 4 ? k.max.z : k.min.z);
      if (v.clone().applyMatrix4(this.camera.matrixWorldInverse).z > -this.camera.near) return null; // kameranın arkasında
      v.project(this.camera);
      const x = (v.x * 0.5 + 0.5) * w, y = (0.5 - v.y * 0.5) * h;
      x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y);
    }
    const pay = 6;
    x0 = Math.max(0, Math.floor(x0 - pay)); y0 = Math.max(0, Math.floor(y0 - pay));
    x1 = Math.min(w, Math.ceil(x1 + pay)); y1 = Math.min(h, Math.ceil(y1 + pay));
    if (x1 <= x0 || y1 <= y0) return { bos: true };
    return { x0, y0, x1, y1 };
  }

  _konturCiz() {
    const r = this.renderer;
    const kam = this.camera;
    const w = this.kap.clientWidth, h = this.kap.clientHeight;
    const d = this._konturDikdortgen(w, h) || { x0: 0, y0: 0, x1: w, y1: h };
    if (d.bos) return;
    // yalnız ilgili bölgede çalış: maske ve kontur geçişi makasla sınırlı
    const dpr = r.getPixelRatio();
    const katman = kam.layers.mask;
    this.maske.scissor.set(d.x0 * dpr, (h - d.y1) * dpr, (d.x1 - d.x0) * dpr, (d.y1 - d.y0) * dpr).floor();
    this.maske.scissorTest = true;
    r.setRenderTarget(this.maske);
    r.clear(true, false, false);
    this.scene.overrideMaterial = this.maskeSecili;
    kam.layers.set(1);
    r.render(this.scene, kam);
    r.autoClear = false;
    this.scene.overrideMaterial = this.maskeUzerinde;
    kam.layers.set(2);
    r.render(this.scene, kam);
    this.scene.overrideMaterial = null;
    kam.layers.mask = katman;
    r.setRenderTarget(null);
    const pay = 2;
    r.setScissor(d.x0 + pay, h - d.y1 + pay, Math.max(0, d.x1 - d.x0 - 2 * pay), Math.max(0, d.y1 - d.y0 - 2 * pay));
    r.setScissorTest(true);
    r.render(this.konturSahne, this.konturKamera);
    r.setScissorTest(false);
    r.autoClear = true;
  }

  _dongu(zaman) {
    requestAnimationFrame(this._dongu);
    if (this.animasyon) this._animasyonAdim(zaman);
    const b = this.bosluk;
    if (b.sol !== b.hedefSol || b.alt !== b.hedefAlt) {
      const yaklas = (a, h) => (Math.abs(h - a) < 0.5 ? h : a + (h - a) * 0.25);
      b.sol = yaklas(b.sol, b.hedefSol);
      b.alt = yaklas(b.alt, b.hedefAlt);
      this._projeksiyon();
      this.kirli = true;
    }
    if (this.controls.update()) this.kirli = true;
    olay.emit('sahne:tik');
    if (!this.kirli) return;
    this.kirli = false;
    const uz = this.camera.position.distanceTo(this.controls.target);
    const near = Math.max(this.boyut * 2e-4, uz * 0.01);
    const far = uz + this.boyut * 30;
    if (Math.abs(near - this.camera.near) / near > 0.05 || Math.abs(far - this.camera.far) / far > 0.05) {
      this.camera.near = near;
      this.camera.far = far;
      this.camera.updateProjectionMatrix();
    }
    this.scene.updateMatrixWorld();
    olay.emit('sahne:oncesi');
    this.renderer.shadowMap.needsUpdate = true;
    this.renderer.render(this.scene, this.camera);
    if (this.konturVar) this._konturCiz();
    this._gizmoGuncelle();
    olay.emit('sahne:cizildi');
  }

  ciz() { this.kirli = true; }

  // ------------------------------------------------------------ model
  temizle() {
    this.nesil++;
    for (const p of this.parcalar.values()) {
      p.malzeme.dispose();
      p.kenarMalzeme.dispose();
      p.yayMalzeme.dispose();
      p.boru?.dispose();
    }
    for (const g of this.geoOnbellek?.values() || []) {
      g.then?.((x) => { x?.g.dispose(); x?.kenar.dispose(); }).catch(() => {});
    }
    this.geoOnbellek = new Map();
    this.parcalar.clear();
    this.modelGrup.clear();
    this.surucuTemizle();
    this.surucuYerel.clear();
    this._ilkSigdir = false;
    this.kirli = true;
  }

  async _geoYukle(url) {
    const yanit = await fetch(url, { cache: 'no-cache' });
    if (!yanit.ok) throw new Error(`${url}: ${yanit.status}`);
    const tampon = await yanit.arrayBuffer();
    let g = this.yukleyici.parse(tampon);
    g.deleteAttribute('color');
    const ucgen = g.attributes.position.count / 3;
    // toCreasedNormals ve EdgesGeometry tepe noktalarını sabit ondalık hassasiyetle eşler:
    // metre yerine mm biriminde hesaplayıp geri ölçekle
    g.scale(1000, 1000, 1000);
    if (ucgen < 400000) g = toCreasedNormals(g, THREE.MathUtils.degToRad(35));
    const kenar = new THREE.EdgesGeometry(g, 32);
    kenar.scale(0.001, 0.001, 0.001);
    g.scale(0.001, 0.001, 0.001);
    g.computeBoundingBox();
    g.computeBoundingSphere();
    return { g, kenar };
  }

  _geo(url) {
    if (!this.geoOnbellek.has(url)) this.geoOnbellek.set(url, this._geoYukle(url));
    return this.geoOnbellek.get(url);
  }

  /** Yeni modeli yükler (ağları indirir). ilerleme(0..1, mesaj) çağrılır. */
  async modelYukle(model, ilerleme) {
    this.temizle();
    const nesil = this.nesil;
    this.yukari.set(...(Array.isArray(model.up) && model.up.length === 3 ? model.up : [0, 1, 0])).normalize();
    this.camera.up.copy(this.yukari);
    const urller = [...new Set(model.parts.map((p) => p.mesh_url).filter(Boolean))];
    let biten = 0;
    const hatali = [];
    await Promise.all(urller.map((u) => this._geo(u).then(() => {}, () => { hatali.push(u); }).finally(() => {
      biten++;
      ilerleme?.(biten / urller.length, 'Parça ağları yükleniyor…');
    })));
    if (nesil !== this.nesil) return false;
    for (const pv of model.parts) {
      let geo = null;
      try { geo = pv.mesh_url ? await this._geo(pv.mesh_url) : null; } catch { geo = null; }
      this._parcaKur(pv, geo);
    }
    this._ortamKur(model);
    this.sigdir(false);
    this.kirli = true;
    return { hatali };
  }

  _parcaKur(pv, geo) {
    const renk = new THREE.Color().setRGB(...(pv.color || [0.7, 0.72, 0.75]), THREE.SRGBColorSpace);
    const malzeme = new THREE.MeshStandardMaterial({ color: renk, metalness: 0.15, roughness: 0.55 });
    const yayMalzeme = new THREE.MeshStandardMaterial({ color: renk, metalness: 0.45, roughness: 0.32, side: THREE.DoubleSide });
    const kenarMalzeme = new THREE.LineBasicMaterial({ color: KENAR_RENK, transparent: true, opacity: 0.28, depthWrite: false });
    const grup = new THREE.Group();
    grup.userData.parcaId = pv.id;
    const mesh = new THREE.Mesh(geo ? geo.g : new THREE.BufferGeometry(), malzeme);
    mesh.castShadow = true;
    mesh.userData.parcaId = pv.id;
    const kenar = new THREE.LineSegments(geo ? geo.kenar : new THREE.BufferGeometry(), kenarMalzeme);
    kenar.raycast = () => {};
    grup.add(mesh, kenar);
    const m = new THREE.Matrix4();
    const t = pv.transform && pv.transform.length === 16 ? pv.transform : [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1];
    m.set(...t);
    const p0 = new THREE.Vector3(), q0 = new THREE.Quaternion(), olc = new THREE.Vector3();
    m.decompose(p0, q0, olc);
    grup.position.copy(p0);
    grup.quaternion.copy(q0);
    this.modelGrup.add(grup);
    const p = { id: pv.id, veri: pv, grup, mesh, kenar, malzeme, yayMalzeme, kenarMalzeme, boru: null, p0, q0, rol: pv.role };
    this.parcalar.set(pv.id, p);
    this._rolGorunum(p);
  }

  _rolGorunum(p) {
    const gizli = p.rol === 'ignore';
    p.grup.visible = !gizli;
    if (p.boru) p.boru.mesh.visible = !gizli && p.boru.mesh.visible;
  }

  /** Aynı parça kümesine sahip yeni model iletisi: ağları yeniden yüklemeden günceller. */
  modelGuncelle(model) {
    for (const pv of model.parts) {
      const p = this.parcalar.get(pv.id);
      if (!p) continue;
      p.veri = pv;
      p.rol = pv.role;
      const renk = new THREE.Color().setRGB(...(pv.color || [0.7, 0.72, 0.75]), THREE.SRGBColorSpace);
      p.malzeme.color.copy(renk);
      p.yayMalzeme.color.copy(renk);
      if (!yayMi(p.rol) && p.boru) p.boru.mesh.visible = false;
      this._rolGorunum(p);
    }
    this.kirli = true;
  }

  // ------------------------------------------------------------ zemin, ışık
  _modelKutusu(model) {
    const k = new THREE.Box3();
    for (const p of model?.parts || []) {
      if (p.role === 'ignore' || !p.bbox) continue;
      k.expandByPoint(new THREE.Vector3(...p.bbox[0]));
      k.expandByPoint(new THREE.Vector3(...p.bbox[1]));
    }
    if (k.isEmpty()) {
      for (const p of this.parcalar.values()) if (p.grup.visible) k.expandByObject(p.grup);
    }
    if (k.isEmpty()) k.setFromCenterAndSize(new THREE.Vector3(), new THREE.Vector3(0.1, 0.1, 0.1));
    return k;
  }

  _ortamKur(model) {
    this.zemin.clear();
    const kutu = this._modelKutusu(model);
    const boy = kutu.getSize(new THREE.Vector3());
    const S = Math.max(boy.x, boy.y, boy.z, 1e-3);
    this.boyut = S;
    kutu.getCenter(this.merkez);
    const up = this.yukari;
    // zemin düzlemi: kutunun 'yukarı' yöndeki en alt noktası
    let enAlt = Infinity;
    for (let i = 0; i < 8; i++) {
      const v = new THREE.Vector3(i & 1 ? kutu.max.x : kutu.min.x, i & 2 ? kutu.max.y : kutu.min.y, i & 4 ? kutu.max.z : kutu.min.z);
      enAlt = Math.min(enAlt, v.dot(up));
    }
    const yer = this.merkez.clone().addScaledVector(up, enAlt - this.merkez.dot(up) - S * 0.002);
    const donus = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), up);

    const adim = guzelAdim(S / 12);
    const buyuk = adim * 5;
    const yari = Math.ceil((S * 2.2) / buyuk) * buyuk;
    const izgara = new THREE.Group();
    izgara.add(this._izgaraCizgileri(yari, adim, 0.16, buyuk));
    izgara.add(this._izgaraCizgileri(yari, buyuk, 0.34));
    izgara.position.copy(yer).addScaledVector(up, S * 1e-4);
    izgara.quaternion.copy(donus);
    izgara.renderOrder = -1;
    this.zemin.add(izgara);

    const golge = new THREE.Mesh(new THREE.PlaneGeometry(yari * 2, yari * 2), new THREE.ShadowMaterial({ color: 0x1b2432, opacity: 0.16, depthWrite: false }));
    golge.rotation.x = -Math.PI / 2;
    const gg = new THREE.Group();
    gg.add(golge);
    gg.position.copy(yer);
    gg.quaternion.copy(donus);
    golge.receiveShadow = true;
    this.zemin.add(gg);
    this.izgaraBilgi = { adim, buyuk };

    // ışıklar modele göre
    const yan = new THREE.Vector3(1, 0, 0.6);
    if (Math.abs(yan.clone().normalize().dot(up)) > 0.9) yan.set(0, 0, 1);
    const yon = up.clone().multiplyScalar(2.2).add(yan.clone().multiplyScalar(1.0)).add(new THREE.Vector3(0.3, 0, 0.9)).normalize();
    this.isik.position.copy(this.merkez).addScaledVector(yon, S * 3);
    this.isik.target.position.copy(this.merkez);
    const sc = this.isik.shadow.camera;
    const e = S * 1.1;
    sc.left = -e; sc.right = e; sc.top = e; sc.bottom = -e;
    sc.near = S * 0.5; sc.far = S * 6;
    sc.updateProjectionMatrix();
    this.isik.shadow.normalBias = S * 0.002;
    this.dolgu.position.copy(this.merkez).addScaledVector(new THREE.Vector3(-1, 0.4, -0.8).normalize(), S * 3);
    this.dolgu.target.position.copy(this.merkez);
    this.hemi.position.copy(up);
    this.controls.minDistance = S * 0.02;
    this.controls.maxDistance = S * 40;
  }

  _izgaraCizgileri(yari, adim, opaklik, atla = 0) {
    const n = Math.round(yari / adim);
    const parca = 10;
    const poz = [], renk = [];
    const sol = (x) => Math.max(0, 1 - Math.pow(Math.max(0, x - 0.15) / 0.85, 1.6));
    const c = new THREE.Color('#7b8794');
    const ekle = (x0, z0, x1, z1) => {
      for (let s = 0; s < parca; s++) {
        for (const t of [s / parca, (s + 1) / parca]) {
          const x = x0 + (x1 - x0) * t, z = z0 + (z1 - z0) * t;
          poz.push(x, 0, z);
          const a = sol(Math.hypot(x, z) / yari) * opaklik;
          renk.push(c.r, c.g, c.b, a);
        }
      }
    };
    for (let i = -n; i <= n; i++) {
      const v = i * adim;
      if (atla && Math.abs(Math.round(v / atla) * atla - v) < adim * 0.01) continue;
      ekle(v, -yari, v, yari);
      ekle(-yari, v, yari, v);
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.Float32BufferAttribute(poz, 3));
    g.setAttribute('color', new THREE.Float32BufferAttribute(renk, 4));
    const m = new THREE.LineBasicMaterial({ vertexColors: true, transparent: true, depthWrite: false });
    const l = new THREE.LineSegments(g, m);
    l.raycast = () => {};
    return l;
  }

  // ------------------------------------------------------------ kare uygulama
  kareUygula(kare) {
    for (const p of this.parcalar.values()) {
      const o = govdeOfset(kare, p.id);
      if (o >= 0) {
        const b = kare.b;
        p.grup.position.set(b[o], b[o + 1], b[o + 2]);
        p.grup.quaternion.set(b[o + 4], b[o + 5], b[o + 6], b[o + 3]).normalize();
      } else {
        p.grup.position.copy(p.p0);
        p.grup.quaternion.copy(p.q0);
      }
      const y = yayMi(p.rol) && kare && kare.s ? kare.s[p.id] : null;
      if (y && y.p && y.p.length >= 6 && p.rol !== 'ignore') {
        if (!p.boru) {
          p.boru = new Boru(p.yayMalzeme);
          p.boru.mesh.userData.parcaId = p.id;
          this.modelGrup.add(p.boru.mesh);
          this._katmanUygula(p);
        }
        p.boru.guncelle(y.p, Math.max(y.r || 0, this.boyut * 4e-4));
        p.mesh.visible = false;
        p.kenar.visible = false;
      } else {
        if (p.boru) p.boru.mesh.visible = false;
        p.mesh.visible = true;
        p.kenar.visible = true;
      }
    }
    this.modelGrup.updateMatrixWorld(true);
    this._surucuKonumla();
    this.kirli = true;
  }

  // ------------------------------------------------------------ vurgu / seçim
  _katmanUygula(p) {
    for (const o of [p.mesh, p.boru?.mesh]) {
      if (!o) continue;
      o.layers.set(0);
      if (p.katman) o.layers.enable(p.katman);
    }
  }

  vurguGuncelle() {
    let kontur = false;
    const secili = durum.secili;
    const uz = durum.uzerinde;
    for (const p of this.parcalar.values()) {
      const s = p.id === secili;
      const h = !s && (p.id === uz || this.vurgular.has(p.id));
      const k = s ? 0.14 : h ? 0.07 : 0;
      for (const m of [p.malzeme, p.yayMalzeme]) {
        if (k) m.emissive.copy(VURGU).multiplyScalar(k);
        else m.emissive.copy(SIFIR);
      }
      p.kenarMalzeme.color.copy(s ? VURGU : KENAR_RENK);
      p.kenarMalzeme.opacity = s ? 0.75 : h ? 0.45 : 0.28;
      p.katman = s ? 1 : h ? 2 : 0;
      this._katmanUygula(p);
      if (p.katman) kontur = true;
    }
    this.konturVar = kontur;
    this.kirli = true;
  }

  vurgula(idler) {
    this.vurgular = new Set(idler || []);
    this.vurguGuncelle();
  }

  // ------------------------------------------------------------ kamera
  gorunurKutu() {
    const k = new THREE.Box3();
    for (const p of this.parcalar.values()) {
      if (!p.grup.visible) continue;
      if (p.mesh.visible && p.mesh.geometry.boundingBox) k.expandByObject(p.mesh);
      if (p.boru?.mesh.visible) k.union(p.boru.geo.boundingBox);
    }
    return k;
  }

  sigdir(anim = true, yon = null) {
    const k = this.gorunurKutu();
    if (k.isEmpty()) k.setFromCenterAndSize(this.merkez, new THREE.Vector3(this.boyut, this.boyut, this.boyut));
    const kure = k.getBoundingSphere(new THREE.Sphere());
    const R = Math.max(kure.radius, 1e-4);
    const fov = THREE.MathUtils.degToRad(this.camera.fov);
    const fovYatay = 2 * Math.atan(Math.tan(fov / 2) * this.camera.aspect);
    const uz = (R / Math.sin(Math.min(fov, fovYatay) / 2)) * 1.08;
    let d = yon ? yon.clone().normalize() : this.camera.position.clone().sub(this.controls.target).normalize();
    if (!yon && (!this._ilkSigdir || d.lengthSq() < 0.5)) {
      d = this._izoYon();
      this._ilkSigdir = true;
    }
    const hedef = kure.center.clone();
    // köşeleri kadraja sığdıracak uzaklığı birkaç adımda iyileştir (küre fazla tutucudur)
    const kam = this.camera.clone();
    let uzaklik = uz;
    const kose = new THREE.Vector3();
    for (let n = 0; n < 4; n++) {
      kam.position.copy(hedef).addScaledVector(d, uzaklik);
      kam.up.copy(this.camera.up);
      kam.lookAt(hedef);
      kam.updateMatrixWorld(true);
      kam.near = uzaklik * 0.01; kam.far = uzaklik * 10;
      kam.updateProjectionMatrix();
      let enX = 0, enY = 0;
      for (let i = 0; i < 8; i++) {
        kose.set(i & 1 ? k.max.x : k.min.x, i & 2 ? k.max.y : k.min.y, i & 4 ? k.max.z : k.min.z).project(kam);
        enX = Math.max(enX, Math.abs(kose.x)); enY = Math.max(enY, Math.abs(kose.y));
      }
      const olcek = Math.max(enX / 0.8, enY / 0.78);
      if (!Number.isFinite(olcek) || olcek <= 0) break;
      uzaklik *= 0.35 + 0.65 * olcek;
    }
    const konum = hedef.clone().addScaledVector(d, uzaklik);
    if (!anim) {
      this.controls.target.copy(hedef);
      this.camera.position.copy(konum);
      this.camera.lookAt(hedef);
      this.controls.update();
      this.kirli = true;
      return;
    }
    this._animasyonBaslat(konum, hedef);
  }

  _izoYon() {
    const up = this.yukari;
    if (Math.abs(up.y) > 0.9) return new THREE.Vector3(0.78, 0.62 * Math.sign(up.y), 1.2).normalize();
    if (Math.abs(up.z) > 0.9) return new THREE.Vector3(0.78, -1.2, 0.62 * Math.sign(up.z)).normalize();
    return new THREE.Vector3(0.62 * Math.sign(up.x), 0.78, 1.2).normalize();
  }

  /** Belirli bir yönden bak (yön: hedeften kameraya). */
  bak(yon) {
    const d = yon.clone().normalize();
    // tam yukarıdan bakarken 'up' tekilliğini önle
    if (Math.abs(d.dot(this.yukari)) > 0.999) d.addScaledVector(this._izoYon(), 1e-3).normalize();
    this.sigdir(true, d);
  }

  izometrik() { this.sigdir(true, this._izoYon()); }

  _animasyonBaslat(konum, hedef) {
    this.animasyon = {
      t0: performance.now(), sure: 380,
      k0: this.camera.position.clone(), h0: this.controls.target.clone(),
      k1: konum, h1: hedef,
    };
  }

  _animasyonAdim(zaman) {
    const a = this.animasyon;
    const t = Math.min(1, ((zaman || performance.now()) - a.t0) / a.sure);
    const e = 1 - Math.pow(1 - t, 3);
    // hedefe göre küresel ara değer: yön + uzaklık ayrı
    const h = a.h0.clone().lerp(a.h1, e);
    const v0 = a.k0.clone().sub(a.h0), v1 = a.k1.clone().sub(a.h1);
    const l = THREE.MathUtils.lerp(v0.length(), v1.length(), e);
    const q = new THREE.Quaternion().setFromUnitVectors(v0.clone().normalize(), v1.clone().normalize());
    const v = v0.clone().normalize().applyQuaternion(new THREE.Quaternion().slerp(q, e)).multiplyScalar(l);
    this.controls.target.copy(h);
    this.camera.position.copy(h).add(v);
    this.camera.lookAt(h);
    this.kirli = true;
    if (t >= 1) this.animasyon = null;
  }

  // ------------------------------------------------------------ seçme (raycast)
  _ndc(clientX, clientY) {
    const r = this.renderer.domElement.getBoundingClientRect();
    return new THREE.Vector2(((clientX - r.left) / r.width) * 2 - 1, -((clientY - r.top) / r.height) * 2 + 1);
  }

  isin(clientX, clientY) {
    this.ray.setFromCamera(this._ndc(clientX, clientY), this.camera);
    return this.ray.ray.clone();
  }

  sec(clientX, clientY) {
    this.ray.setFromCamera(this._ndc(clientX, clientY), this.camera);
    const hedefler = [];
    for (const p of this.parcalar.values()) {
      if (!p.grup.visible) continue;
      if (p.mesh.visible) hedefler.push(p.mesh);
      if (p.boru?.mesh.visible) hedefler.push(p.boru.mesh);
    }
    const isabet = this.ray.intersectObjects(hedefler, false)[0];
    if (!isabet) return null;
    const normal = isabet.face ? isabet.face.normal.clone().transformDirection(isabet.object.matrixWorld) : this.ray.ray.direction.clone().negate();
    if (normal.dot(this.ray.ray.direction) > 0) normal.negate();
    return { id: isabet.object.userData.parcaId, nokta: isabet.point.clone(), normal, uzaklik: isabet.distance };
  }

  /** Dünya noktasının kap içindeki piksel konumu. */
  ekranKonumu(v) {
    const p = v.clone().project(this.camera);
    const w = this.kap.clientWidth, h = this.kap.clientHeight;
    return { x: (p.x * 0.5 + 0.5) * w, y: (-p.y * 0.5 + 0.5) * h, gorunur: p.z > -1 && p.z < 1 };
  }

  parcaMerkezi(id) {
    const p = this.parcalar.get(id);
    if (!p) return null;
    const k = new THREE.Box3();
    if (p.boru?.mesh.visible) k.copy(p.boru.geo.boundingBox);
    else k.setFromObject(p.mesh);
    return k.isEmpty() ? null : k.getCenter(new THREE.Vector3());
  }

  // ------------------------------------------------------------ sürücü görselleri
  surucuTemizle() {
    for (const g of this.surucuGorsel.values()) {
      g.grup.traverse((o) => { o.geometry?.dispose(); o.material?.dispose(); });
    }
    this.surucuGorsel.clear();
    this.surucuGrup.clear();
    this.kirli = true;
  }

  suruculeriCiz(suruculer) {
    this.surucuTemizle();
    const S = this.boyut;
    for (const d of suruculer || []) {
      const p = this.parcalar.get(d.part);
      if (!p) continue;
      const nokta = new THREE.Vector3(...(d.point || p.p0.toArray()));
      const yon = new THREE.Vector3(...(d.dir || [0, 1, 0])).normalize();
      let yerel = this.surucuYerel.get(d.id);
      const grup = new THREE.Group();
      const renk = d.kind === 'motor' ? MOTOR_RENK : KUVVET_RENK;
      const m = new THREE.MeshStandardMaterial({ color: renk, emissive: renk, emissiveIntensity: 0.25, roughness: 0.5, transparent: true, opacity: d.enabled === false ? 0.3 : 0.95 });
      if (d.kind === 'motor') {
        // parçanın eksen üzerindeki üst yüzüne yerleştir
        const kutu = new THREE.Box3().setFromObject(p.mesh);
        let ust = 0, yaricap = S * 0.08;
        if (!kutu.isEmpty()) {
          for (let i = 0; i < 8; i++) {
            const v = new THREE.Vector3(i & 1 ? kutu.max.x : kutu.min.x, i & 2 ? kutu.max.y : kutu.min.y, i & 4 ? kutu.max.z : kutu.min.z);
            ust = Math.max(ust, v.sub(nokta).dot(yon));
          }
          const b = kutu.getSize(new THREE.Vector3());
          yaricap = THREE.MathUtils.clamp(Math.max(b.x, b.y, b.z) * 0.32, S * 0.035, S * 0.14);
        }
        const merkez = nokta.clone().addScaledVector(yon, ust + S * 0.012);
        if (!yerel) {
          yerel = { nokta: p.grup.worldToLocal(merkez.clone()) };
          this.surucuYerel.set(d.id, yerel);
        }
        const kalin = yaricap * 0.07;
        const yay = new THREE.Mesh(new THREE.TorusGeometry(yaricap, kalin, 10, 56, Math.PI * 1.5), m);
        const ucAci = Math.PI * 1.5 * (d.value < 0 ? 0 : 1);
        const koni = new THREE.Mesh(new THREE.ConeGeometry(kalin * 2.6, kalin * 6, 16), m);
        koni.position.set(Math.cos(ucAci) * yaricap, Math.sin(ucAci) * yaricap, 0);
        koni.rotation.z = ucAci + (d.value < 0 ? Math.PI : 0);
        const mil = new THREE.Mesh(new THREE.CylinderGeometry(kalin * 0.9, kalin * 0.9, yaricap * 0.9, 10), m);
        mil.rotation.x = Math.PI / 2;
        mil.position.z = -yaricap * 0.2;
        const ic = new THREE.Group();
        ic.add(yay, koni, mil);
        ic.quaternion.setFromUnitVectors(new THREE.Vector3(0, 0, 1), yon);
        grup.add(ic);
      } else {
        if (!yerel) {
          yerel = { nokta: p.grup.worldToLocal(nokta.clone()) };
          this.surucuYerel.set(d.id, yerel);
        }
        const L = S * 0.16, kalin = S * 0.006;
        const govde = new THREE.Mesh(new THREE.CylinderGeometry(kalin, kalin, L * 0.72, 12), m);
        govde.position.y = L * 0.64;
        const uc = new THREE.Mesh(new THREE.ConeGeometry(kalin * 3, L * 0.28, 18), m);
        uc.position.y = L * 0.14;
        uc.rotation.x = Math.PI;
        const ic = new THREE.Group();
        ic.add(govde, uc);
        // ok yerelde -Y yönünü gösterir, ucu orijinde (uygulama noktası)
        ic.quaternion.setFromUnitVectors(new THREE.Vector3(0, -1, 0), yon);
        grup.add(ic);
      }
      grup.traverse((o) => { o.raycast = () => {}; o.renderOrder = 5; });
      this.surucuGrup.add(grup);
      this.surucuGorsel.set(d.id, { grup, parca: d.part, yerel });
    }
    this._surucuKonumla();
    this.kirli = true;
  }

  _surucuKonumla() {
    for (const g of this.surucuGorsel.values()) {
      const p = this.parcalar.get(g.parca);
      if (!p) continue;
      g.grup.position.copy(g.yerel.nokta).applyMatrix4(p.grup.matrixWorld);
      g.grup.visible = p.grup.visible;
    }
  }

  // ------------------------------------------------------------ yön göstergesi (SVG)
  _gizmoKur() {
    const ns = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(ns, 'svg');
    svg.setAttribute('class', 'gizmo');
    svg.setAttribute('viewBox', '-50 -50 100 100');
    this.kap.append(svg);
    this.gizmo = { svg, oge: [] };
    const eksen = [
      { ad: 'X', v: new THREE.Vector3(1, 0, 0), renk: '#e5484d', ipucu: 'Sağdan bak (X)' },
      { ad: 'Y', v: new THREE.Vector3(0, 1, 0), renk: '#30a46c', ipucu: 'Üstten bak (Y)' },
      { ad: 'Z', v: new THREE.Vector3(0, 0, 1), renk: '#3e63dd', ipucu: 'Önden bak (Z)' },
    ];
    for (const e of eksen) {
      for (const isaret of [1, -1]) {
        const g = document.createElementNS(ns, 'g');
        g.setAttribute('class', 'gizmo-eksen');
        const cizgi = document.createElementNS(ns, 'line');
        cizgi.setAttribute('stroke', e.renk);
        cizgi.setAttribute('stroke-width', isaret > 0 ? '2.6' : '0');
        cizgi.setAttribute('stroke-linecap', 'round');
        const daire = document.createElementNS(ns, 'circle');
        daire.setAttribute('r', isaret > 0 ? '9' : '6');
        daire.setAttribute('fill', isaret > 0 ? e.renk : '#fff');
        daire.setAttribute('stroke', e.renk);
        daire.setAttribute('stroke-width', isaret > 0 ? '0' : '1.6');
        const yazi = document.createElementNS(ns, 'text');
        yazi.textContent = isaret > 0 ? e.ad : '';
        yazi.setAttribute('text-anchor', 'middle');
        yazi.setAttribute('dominant-baseline', 'central');
        const baslik = document.createElementNS(ns, 'title');
        baslik.textContent = isaret > 0 ? e.ipucu : e.ipucu.replace('Sağdan', 'Soldan').replace('Üstten', 'Alttan').replace('Önden', 'Arkadan').replace('(', '(-');
        g.append(baslik, cizgi, daire, yazi);
        g.addEventListener('click', (ev) => { ev.stopPropagation(); this.bak(e.v.clone().multiplyScalar(isaret)); });
        svg.append(g);
        this.gizmo.oge.push({ g, cizgi, daire, yazi, v: e.v.clone().multiplyScalar(isaret) });
      }
    }
  }

  _gizmoGuncelle() {
    const qi = this.camera.quaternion.clone().invert();
    const R = 32;
    const sirali = this.gizmo.oge.map((o) => {
      const v = o.v.clone().applyQuaternion(qi);
      return { o, v };
    }).sort((a, b) => a.v.z - b.v.z);
    for (const { o, v } of sirali) {
      const x = v.x * R, y = -v.y * R;
      o.cizgi.setAttribute('x1', '0'); o.cizgi.setAttribute('y1', '0');
      o.cizgi.setAttribute('x2', x.toFixed(2)); o.cizgi.setAttribute('y2', y.toFixed(2));
      o.daire.setAttribute('cx', x.toFixed(2)); o.daire.setAttribute('cy', y.toFixed(2));
      o.yazi.setAttribute('x', x.toFixed(2)); o.yazi.setAttribute('y', (y + 0.5).toFixed(2));
      o.g.style.opacity = String(0.55 + 0.45 * (v.z * 0.5 + 0.5));
      this.gizmo.svg.append(o.g); // derinliğe göre sırala
    }
  }
}

export function guzelAdim(x) {
  const us = Math.pow(10, Math.floor(Math.log10(x)));
  const f = x / us;
  return (f < 1.5 ? 1 : f < 3.5 ? 2 : f < 7.5 ? 5 : 10) * us;
}

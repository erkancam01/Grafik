// Ortak durum, olay yolu, roller, biçimlendirme ve küçük DOM yardımcıları.
import { ikon } from './ikonlar.js';

// ---------------------------------------------------------------- olay yolu
const dinleyiciler = new Map();
export const olay = {
  on(ad, fn) {
    if (!dinleyiciler.has(ad)) dinleyiciler.set(ad, new Set());
    dinleyiciler.get(ad).add(fn);
    return () => dinleyiciler.get(ad).delete(fn);
  },
  emit(ad, veri) {
    const k = dinleyiciler.get(ad);
    if (!k) return;
    for (const fn of [...k]) {
      try { fn(veri); } catch (e) { console.error(`[olay ${ad}]`, e); }
    }
  },
};

// ---------------------------------------------------------------- uygulama durumu
export const durum = {
  bagli: false,
  dosya: null,          // hello.file
  model: null,          // son model iletisi
  parcalar: new Map(),  // id -> parça (model.parts öğesi)
  eklemler: [],
  suruculer: [],
  ayar: { precision: 50, gravity: true },
  sunucu: { state: 'idle', message: '', progress: 0 },
  secili: null,         // seçili parça id
  uzerinde: null,       // fare altındaki parça id
  arac: 'sec',
  canli: true,          // false: kayıttan bir kare gösteriliyor
  kare: null,           // ekranda gösterilen (sıkıştırılmış) kare
};

export function calisiyor() { return durum.sunucu.state === 'running'; }
export function modelVar() { return !!durum.model; }

// ---------------------------------------------------------------- roller
export const ROLLER = [
  { k: 'rigid', ad: 'Hareketli', kisa: 'Hareketli', ipucu: 'Rijit parça: montaj ilişkileri ve temasla hareket eder.' },
  { k: 'fixed', ad: 'Sabit', kisa: 'Sabit', ipucu: 'Zemine kilitli; hiç hareket etmez.' },
  { k: 'coil_spring', ad: 'Helezon yay', kisa: 'Helezon yay', ipucu: 'Helezon (baskı/çekme) yay: tel, helis ekseni boyunca esner; basılır, uzar, yana eğilir.' },
  { k: 'wire_spring', ad: 'Tel / mandal yayı', kisa: 'Tel / mandal', ipucu: 'Şekilli tel ya da burulma (mandal) yayı: tel, süpürme yolu boyunca esner.' },
  { k: 'leaf_spring', ad: 'Sac / yaprak yay', kisa: 'Sac / yaprak', ipucu: 'İnce sac şerit: esnek levha gibi bükülür.' },
  { k: 'ignore', ad: 'Hesaba katma', kisa: 'Hesaba katma', ipucu: 'Parça gizlenir ve hesaba katılmaz.' },
];
export const ROL = Object.fromEntries(ROLLER.map((r) => [r.k, r]));
export const YAY_ROLLERI = new Set(['coil_spring', 'wire_spring', 'leaf_spring']);
export const yayMi = (rol) => YAY_ROLLERI.has(rol);

export const MALZEMELER = [
  { k: 'yay_celigi', ad: 'Yay çeliği' },
  { k: 'paslanmaz', ad: 'Paslanmaz çelik' },
  { k: 'pirinc', ad: 'Pirinç' },
  { k: 'fosfor_bronz', ad: 'Fosfor bronzu' },
  { k: 'pom', ad: 'POM plastik' },
];

export const EKLEM_TURU = {
  revolute: 'Döner', prismatic: 'Kayar', cylindrical: 'Silindirik', planar: 'Düzlemsel',
  spherical: 'Küresel', fixed: 'Sabit', parallel: 'Paralel', generic: 'Genel',
};

// ---------------------------------------------------------------- sayı biçimi (Türkçe: ondalık virgül)
const bicimler = new Map();
export function sayi(v, basamak = 2) {
  if (v === null || v === undefined || !Number.isFinite(v)) return '—';
  let f = bicimler.get(basamak);
  if (!f) {
    f = new Intl.NumberFormat('tr-TR', { minimumFractionDigits: basamak, maximumFractionDigits: basamak });
    bicimler.set(basamak, f);
  }
  return f.format(Math.abs(v) < 0.5 * 10 ** -basamak ? 0 : v);
}
/** Metre -> "12,35 mm" */
export const mm = (m, basamak = 2) => (m === null || m === undefined ? '—' : `${sayi(m * 1000, basamak)} mm`);
/** Serbest yazılmış sayıyı çözer ("1,25" ya da "1.25"). */
export function sayiOku(metin) {
  if (typeof metin === 'number') return metin;
  const t = String(metin).trim().replace(/\s/g, '').replace(',', '.');
  if (t === '') return NaN;
  return Number(t);
}
/** Akıllı basamak sayısı: büyüklüğe göre. */
export function akilli(v, birim = '') {
  if (v === null || v === undefined || !Number.isFinite(v)) return '—';
  const a = Math.abs(v);
  const b = a >= 1000 ? 0 : a >= 100 ? 1 : a >= 10 ? 2 : a >= 1 ? 2 : 3;
  return birim ? `${sayi(v, b)} ${birim}` : sayi(v, b);
}

// ---------------------------------------------------------------- DOM
export function el(etiket, ozellik = {}, ...cocuklar) {
  const e = document.createElement(etiket);
  for (const [k, v] of Object.entries(ozellik || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === 'class') e.className = v;
    else if (k === 'html') e.innerHTML = v;
    else if (k === 'text') e.textContent = v;
    else if (k.startsWith('on') && typeof v === 'function') e.addEventListener(k.slice(2), v);
    else if (k === 'style' && typeof v === 'object') Object.assign(e.style, v);
    else if (k === 'dataset') Object.assign(e.dataset, v);
    else if (v === true) e.setAttribute(k, '');
    else e.setAttribute(k, v);
  }
  for (const c of cocuklar.flat()) {
    if (c === null || c === undefined || c === false) continue;
    e.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return e;
}
export const $ = (sec, kok = document) => kok.querySelector(sec);

export function geciktir(fn, ms) {
  let z = null;
  const g = (...a) => {
    clearTimeout(z);
    z = setTimeout(() => { z = null; fn(...a); }, ms);
  };
  g.hemen = (...a) => { clearTimeout(z); z = null; fn(...a); };
  g.iptal = () => { clearTimeout(z); z = null; };
  return g;
}

export function renkCss(c) {
  if (!c) return '#9aa3ad';
  const h = (x) => Math.round(Math.max(0, Math.min(1, x)) * 255).toString(16).padStart(2, '0');
  return `#${h(c[0])}${h(c[1])}${h(c[2])}`;
}

export function dosyaAdi(yol) {
  if (!yol) return '';
  return String(yol).split(/[\\/]/).pop();
}

// ---------------------------------------------------------------- bildirimler
let toastKap = null;
export function toast(metin, seviye = 'info', sure) {
  if (!toastKap) toastKap = document.getElementById('toastlar');
  if (!toastKap) return;
  const ikonAd = seviye === 'error' ? 'hata' : seviye === 'warn' ? 'uyari' : seviye === 'ok' ? 'tamam' : 'bilgi';
  const kapat = () => {
    t.classList.add('cikiyor');
    setTimeout(() => t.remove(), 220);
  };
  const t = el('div', { class: `toast toast-${seviye}`, role: seviye === 'error' ? 'alert' : 'status' },
    el('span', { class: 'toast-ikon', html: ikon[ikonAd] }),
    el('span', { class: 'toast-metin', text: metin }),
    el('button', { class: 'toast-kapat', title: 'Kapat', 'aria-label': 'Kapat', html: ikon.kapat, onclick: kapat }));
  toastKap.append(t);
  while (toastKap.children.length > 4) toastKap.firstElementChild.remove();
  setTimeout(kapat, sure ?? (seviye === 'error' ? 8000 : seviye === 'warn' ? 6000 : 3800));
}

// ---------------------------------------------------------------- rol menüsü (küçük açılır liste)
let acikMenu = null;
export function menuKapat() {
  if (!acikMenu) return;
  acikMenu.temizle();
  acikMenu = null;
}
/** Rol seçim menüsünü 'capa' öğesinin altında açar. */
export function rolMenusuAc(capa, mevcut, oneri, sec) {
  const ayni = acikMenu && acikMenu.capa === capa;
  menuKapat();
  if (ayni) return;
  const m = el('div', { class: 'rol-menu', role: 'menu' },
    ROLLER.map((r) => el('button', {
      class: `rol-menu-oge${r.k === mevcut ? ' aktif' : ''}`, role: 'menuitemradio', 'aria-checked': r.k === mevcut ? 'true' : 'false',
      title: r.ipucu,
      onclick: (e) => { e.stopPropagation(); menuKapat(); if (r.k !== mevcut) sec(r.k); },
    },
    el('span', { class: `rol-nokta rol-${r.k}` }),
    el('span', { class: 'rol-menu-metin' }, el('span', { class: 'rol-menu-ad' }, r.ad), el('span', { class: 'rol-menu-ipucu' }, r.ipucu)),
    r.k === oneri ? el('span', { class: 'rol-menu-oneri', title: 'Otomatik önerilen rol' }, 'öneri') : null,
    r.k === mevcut ? el('span', { class: 'rol-menu-tik', html: ikon.tamam }) : null)));
  document.body.append(m);
  const r = capa.getBoundingClientRect();
  const w = m.offsetWidth, h = m.offsetHeight;
  // satırdaki parça adını örtmemek için çipin sol kenarından aç; sığmazsa sağa hizala
  let x = r.left;
  if (x + w > window.innerWidth - 8) x = Math.max(8, r.right - w);
  let y = r.bottom + 4;
  if (y + h > window.innerHeight - 8) y = Math.max(8, r.top - h - 4);
  m.style.left = `${x}px`;
  m.style.top = `${y}px`;
  capa.classList.add('acik');
  const disari = (e) => { if (!m.contains(e.target) && e.target !== capa && !capa.contains(e.target)) menuKapat(); };
  const tus = (e) => { if (e.key === 'Escape') { e.stopPropagation(); menuKapat(); capa.focus(); } };
  setTimeout(() => document.addEventListener('pointerdown', disari, true), 0);
  document.addEventListener('keydown', tus, true);
  window.addEventListener('resize', menuKapat);
  acikMenu = {
    capa,
    temizle() {
      m.remove();
      capa.classList.remove('acik');
      document.removeEventListener('pointerdown', disari, true);
      document.removeEventListener('keydown', tus, true);
      window.removeEventListener('resize', menuKapat);
    },
  };
  m.querySelector('.rol-menu-oge.aktif, .rol-menu-oge')?.focus();
}

// Grafik çekmecesi: seçilen büyüklüğü kaydedilmiş karelerden zamana göre çizer.
import { olay, durum, el, sayi, yayMi, calisiyor } from './ortak.js';
import { ikon } from './ikonlar.js';

const VURGU = '#2563eb';

function guzelAdimlar(min, max, hedef = 5) {
  if (!(max > min)) { const d = Math.abs(min) * 0.1 || 1; min -= d; max += d; }
  const ham = (max - min) / hedef;
  const us = Math.pow(10, Math.floor(Math.log10(ham)));
  const f = ham / us;
  const adim = (f < 1.5 ? 1 : f < 3 ? 2 : f < 7 ? 5 : 10) * us;
  const a = Math.floor(min / adim) * adim, b = Math.ceil(max / adim) * adim;
  const liste = [];
  for (let v = a; v <= b + adim * 0.5; v += adim) liste.push(Math.abs(v) < adim * 1e-9 ? 0 : v);
  return { liste, adim, min: a, max: b };
}

function basamak(adim) { return Math.max(0, Math.min(4, -Math.floor(Math.log10(adim) + 1e-9))); }

export class Grafik {
  constructor(kap, kayit, zaman, olcum) {
    this.kap = kap;
    this.kayit = kayit;
    this.zaman = zaman;
    this.olcum = olcum;
    this.acik = false;
    this.seri = null;
    this.fare = null;
    this.kirli = true;
    this.son = 0;
    this._kur();
    olay.on('grafik:degistir', () => this.ac(!this.acik));
    olay.on('grafik:goster', (k) => { this.ac(true); this.seriSec(k); });
    olay.on('model', () => this.secenekler());
    olay.on('olcumler', () => this.secenekler());
    olay.on('suruculer', () => this.secenekler());
    olay.on('kare:gosterildi', () => { this.kirli = true; });
    olay.on('kayit:temizlendi', () => { this.kirli = true; });
    olay.on('sahne:tik', () => this._tik());
    new ResizeObserver(() => { this.kirli = true; }).observe(this.tuvalKap);
  }

  _kur() {
    this.secim = el('select', { class: 'secim-girdi grafik-secim', 'aria-label': 'Çizilecek büyüklük', title: 'Çizilecek büyüklüğü seçin' });
    this.secim.addEventListener('change', () => this.seriSec(this.secim.value));
    this.deger = el('div', { class: 'grafik-deger', title: 'Gösterilen karedeki değer' });
    this.tuval = el('canvas', { class: 'grafik-tuval', title: 'Grafiğe tıklayarak o ana gidin' });
    this.tuvalKap = el('div', { class: 'grafik-tuval-kap' }, this.tuval);
    this.ipucu = el('div', { class: 'grafik-ipucu', hidden: true });
    this.tuvalKap.append(this.ipucu);
    this.kap.append(
      el('div', { class: 'grafik-baslik' },
        el('span', { class: 'grafik-ikon', html: ikon.grafik }),
        el('h3', {}, 'Grafik'),
        this.secim,
        this.deger,
        el('button', { class: 'ikon-dugme kucuk', title: 'Grafiği kapat', 'aria-label': 'Kapat', html: ikon.kapat, onclick: () => this.ac(false) })),
      this.tuvalKap);
    this.tuval.addEventListener('pointermove', (e) => { const r = this.tuval.getBoundingClientRect(); this.fare = { x: e.clientX - r.left, y: e.clientY - r.top }; this.kirli = true; });
    this.tuval.addEventListener('pointerleave', () => { this.fare = null; this.kirli = true; });
    this.tuval.addEventListener('click', (e) => {
      if (!this.cizim) return;
      const r = this.tuval.getBoundingClientRect();
      const t = this.cizim.xTers(e.clientX - r.left);
      this.zaman.zamanaGit(t);
    });
    this.secenekler();
  }

  ac(a) {
    this.acik = a;
    this.kap.hidden = !a;
    document.body.classList.toggle('grafik-acik', a);
    olay.emit('grafik:durum', a);
    if (a) {
      this.secenekler();
      if (!this.seri) this.seriSec(this._varsayilan());
      this.kirli = true;
    }
  }

  /** Seçilebilir seriler. */
  tanimlar() {
    const t = [];
    const m = durum.model;
    if (!m) return t;
    for (const p of m.parts) {
      if (!yayMi(p.role)) continue;
      const grup = p.name;
      const y = (a) => (k) => { const v = k.s?.[p.id]?.[a]; return v == null ? null : v; };
      t.push({ k: `yay:${p.id}:length`, grup, ad: `${p.name} — boy`, birim: 'mm', f: y('length'), olcek: 1000 });
      if (p.role === 'coil_spring') {
        t.push({ k: `yay:${p.id}:inner_d`, grup, ad: `${p.name} — iç çap`, birim: 'mm', f: y('inner_d'), olcek: 1000 });
        t.push({ k: `yay:${p.id}:outer_d`, grup, ad: `${p.name} — dış çap`, birim: 'mm', f: y('outer_d'), olcek: 1000 });
      }
      t.push({ k: `yay:${p.id}:force`, grup, ad: `${p.name} — kuvvet`, birim: 'N', f: y('force'), olcek: 1 });
    }
    for (const o of this.olcum.liste) {
      t.push({ k: `olcu:${o.id}`, grup: 'Ölçüler', ad: `${o.ad} — mesafe`, birim: 'mm', f: (k) => this.olcum.kareDegeri(o, k), olcek: 1000 });
    }
    for (const d of durum.suruculer || []) {
      if (d.bekliyor) continue;
      const birim = d.kind === 'motor' ? (d.mode === 'torque' ? 'dev/dk' : 'N·m') : 'N';
      t.push({ k: `surucu:${d.id}`, grup: 'Sürücüler', ad: `${d.label || d.id} — anlık`, birim, f: (k) => k.d?.[d.id]?.value ?? null, olcek: 1, birimKare: (k) => k.d?.[d.id]?.unit });
    }
    t.push({ k: 'genel:temas', grup: 'Genel', ad: 'Temas sayısı', birim: '', f: (k) => k.temas, olcek: 1 });
    t.push({ k: 'genel:rtf', grup: 'Genel', ad: 'Gerçek zaman oranı', birim: '×', f: (k) => k.rtf, olcek: 1 });
    return t;
  }

  secenekler() {
    const t = this.tanimlar();
    this.liste = new Map(t.map((x) => [x.k, x]));
    const onceki = this.seri;
    this.secim.innerHTML = '';
    const gruplar = new Map();
    for (const x of t) {
      if (!gruplar.has(x.grup)) gruplar.set(x.grup, el('optgroup', { label: x.grup }));
      gruplar.get(x.grup).append(el('option', { value: x.k }, x.ad + (x.birim && x.birim !== '×' ? ` (${x.birim})` : '')));
    }
    for (const g of gruplar.values()) this.secim.append(g);
    if (onceki && this.liste.has(onceki)) this.secim.value = onceki;
    else {
      this.seri = this.acik ? this._varsayilan() : null;
      if (this.seri) this.secim.value = this.seri;
    }
    this.kirli = true;
  }

  _varsayilan() {
    const t = [...(this.liste?.keys() || [])];
    const s = durum.secili;
    return t.find((k) => s && k === `yay:${s}:force`) || t.find((k) => k.endsWith(':force')) || t.find((k) => k.startsWith('olcu:')) || t[0] || null;
  }

  seriSec(k) {
    if (k && !this.liste?.has(k)) this.secenekler();
    if (!k || !this.liste?.has(k)) k = this._varsayilan();
    this.seri = k;
    if (k) this.secim.value = k;
    this.kirli = true;
  }

  _tik() {
    if (!this.acik || !this.kirli) return;
    const simdi = performance.now();
    if (calisiyor() && simdi - this.son < 100 && !this.fare) return; // ~10 Hz yeterli
    this.son = simdi;
    this.kirli = false;
    this.ciz();
  }

  ciz() {
    const c = this.tuval;
    const dpr = window.devicePixelRatio || 1;
    const W = this.tuvalKap.clientWidth, H = this.tuvalKap.clientHeight;
    if (W < 10 || H < 10) return;
    if (c.width !== Math.round(W * dpr) || c.height !== Math.round(H * dpr)) {
      c.width = Math.round(W * dpr); c.height = Math.round(H * dpr);
      c.style.width = `${W}px`; c.style.height = `${H}px`;
    }
    const g = c.getContext('2d');
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, W, H);
    g.font = '11px "Segoe UI", system-ui, sans-serif';
    const tanim = this.seri ? this.liste.get(this.seri) : null;
    const kareler = this.kayit.kareler;
    this.cizim = null;
    // veri
    const n = kareler.length;
    const ts = new Float64Array(n), vs = new Float64Array(n);
    let m = 0, vmin = Infinity, vmax = -Infinity;
    let birim = tanim?.birim || '';
    if (tanim) {
      for (let i = 0; i < n; i++) {
        const v = tanim.f(kareler[i]);
        if (v == null || !Number.isFinite(v)) continue;
        const d = v * tanim.olcek;
        ts[m] = kareler[i].t; vs[m] = d; m++;
        if (d < vmin) vmin = d; if (d > vmax) vmax = d;
      }
      if (tanim.birimKare && n) birim = tanim.birimKare(kareler[n - 1]) || birim;
    }
    const gosterilen = durum.kare;
    const gv = tanim && gosterilen ? tanim.f(gosterilen) : null;
    this.deger.textContent = gv == null ? '' : `${sayi(gv * tanim.olcek, Math.abs(gv * tanim.olcek) >= 100 ? 1 : Math.abs(gv * tanim.olcek) >= 10 ? 2 : 3)} ${birim}`.trim();

    if (!tanim || m === 0) {
      g.fillStyle = '#8a93a0';
      g.textAlign = 'center';
      g.textBaseline = 'middle';
      g.font = '13px "Segoe UI", system-ui, sans-serif';
      g.fillText(!durum.model ? 'Model yok' : !tanim ? 'Çizilecek bir büyüklük yok' : 'Henüz veri yok — simülasyonu oynatın', W / 2, H / 2);
      this.ipucu.hidden = true;
      return;
    }
    const t0 = ts[0], t1 = ts[m - 1] - t0 < 1e-3 ? t0 + 1 : ts[m - 1];
    const yAd = guzelAdimlar(vmin, vmax, Math.max(2, Math.round(H / 46)));
    const yb = basamak(yAd.adim);
    g.font = '11px "Segoe UI", system-ui, sans-serif';
    let solBosluk = 0;
    for (const v of yAd.liste) solBosluk = Math.max(solBosluk, g.measureText(sayi(v, yb)).width);
    const sol = Math.ceil(solBosluk) + 14, sag = 14, ust = 20, alt = 24;
    const pw = W - sol - sag, ph = H - ust - alt;
    const x = (t) => sol + ((t - t0) / (t1 - t0)) * pw;
    const y = (v) => ust + (1 - (v - yAd.min) / (yAd.max - yAd.min || 1)) * ph;
    this.cizim = { xTers: (px) => t0 + ((px - sol) / pw) * (t1 - t0) };

    // yatay ızgara + y etiketleri
    g.textAlign = 'right';
    g.textBaseline = 'middle';
    for (const v of yAd.liste) {
      const py = Math.round(y(v)) + 0.5;
      g.strokeStyle = v === 0 ? '#cfd5dc' : '#eef1f4';
      g.lineWidth = 1;
      g.beginPath(); g.moveTo(sol, py); g.lineTo(W - sag, py); g.stroke();
      g.fillStyle = '#6b7480';
      g.fillText(sayi(v, yb), sol - 8, py);
    }
    // x etiketleri
    const xAd = guzelAdimlar(t0, t1, Math.max(2, Math.round(pw / 90)));
    const xb = basamak(xAd.adim);
    g.textAlign = 'center';
    g.textBaseline = 'top';
    for (const t of xAd.liste) {
      if (t < t0 - 1e-9 || t > t1 + 1e-9) continue;
      const px = Math.round(x(t)) + 0.5;
      g.strokeStyle = '#d5dae0';
      g.beginPath(); g.moveTo(px, ust + ph); g.lineTo(px, ust + ph + 4); g.stroke();
      g.fillStyle = '#6b7480';
      g.fillText(`${sayi(t, xb)} s`, px, ust + ph + 7);
    }
    g.strokeStyle = '#cfd5dc';
    g.beginPath(); g.moveTo(sol, ust + ph + 0.5); g.lineTo(W - sag, ust + ph + 0.5); g.stroke();
    // birim
    g.textAlign = 'left';
    g.textBaseline = 'top';
    g.fillStyle = '#8a93a0';
    if (birim) g.fillText(birim, Math.max(2, sol - 8 - g.measureText(birim).width), 1);

    // çizgi (piksel başına min/maks seyreltme)
    g.save();
    g.beginPath(); g.rect(sol, ust - 2, pw, ph + 4); g.clip();
    const yol = new Path2D();
    if (m > pw * 2) {
      let kol = -1, kmin = 0, kmax = 0, ilk = true;
      const bosalt = () => {
        if (kol < 0) return;
        if (ilk) { yol.moveTo(kol, y(kmin)); ilk = false; } else yol.lineTo(kol, y(kmin));
        yol.lineTo(kol, y(kmax));
      };
      for (let i = 0; i < m; i++) {
        const px = Math.round(x(ts[i]));
        if (px !== kol) { bosalt(); kol = px; kmin = kmax = vs[i]; } else { if (vs[i] < kmin) kmin = vs[i]; if (vs[i] > kmax) kmax = vs[i]; }
      }
      bosalt();
    } else {
      for (let i = 0; i < m; i++) { if (i === 0) yol.moveTo(x(ts[i]), y(vs[i])); else yol.lineTo(x(ts[i]), y(vs[i])); }
    }
    // hafif alan dolgusu
    const alan = new Path2D(yol);
    alan.lineTo(x(ts[m - 1]), ust + ph);
    alan.lineTo(x(ts[0]), ust + ph);
    alan.closePath();
    const grd = g.createLinearGradient(0, ust, 0, ust + ph);
    grd.addColorStop(0, 'rgba(37,99,235,0.14)');
    grd.addColorStop(1, 'rgba(37,99,235,0.0)');
    g.fillStyle = grd;
    g.fill(alan);
    g.strokeStyle = VURGU;
    g.lineWidth = 2;
    g.lineJoin = 'round';
    g.lineCap = 'round';
    g.stroke(yol);
    if (m === 1) { g.fillStyle = VURGU; g.beginPath(); g.arc(x(ts[0]), y(vs[0]), 3, 0, Math.PI * 2); g.fill(); }
    g.restore();

    // gösterilen kare imleci
    if (gosterilen && gv != null) {
      const px = Math.round(x(gosterilen.t)) + 0.5;
      g.strokeStyle = durum.canli ? 'rgba(17,24,39,0.18)' : 'rgba(17,24,39,0.55)';
      g.setLineDash([3, 3]);
      g.beginPath(); g.moveTo(px, ust); g.lineTo(px, ust + ph); g.stroke();
      g.setLineDash([]);
      g.fillStyle = '#fff';
      g.strokeStyle = VURGU;
      g.lineWidth = 2;
      g.beginPath(); g.arc(px, y(gv * tanim.olcek), 4, 0, Math.PI * 2); g.fill(); g.stroke();
    }

    // fare: artı imleç + okuma
    const f = this.fare;
    if (f && f.x >= sol && f.x <= W - sag) {
      const t = this.cizim.xTers(f.x);
      let lo = 0, hi = m - 1;
      while (lo < hi) { const md = (lo + hi) >> 1; if (ts[md] < t) lo = md + 1; else hi = md; }
      if (lo > 0 && Math.abs(ts[lo - 1] - t) < Math.abs(ts[lo] - t)) lo--;
      const px = x(ts[lo]), py = y(vs[lo]);
      g.strokeStyle = 'rgba(17,24,39,0.35)';
      g.lineWidth = 1;
      g.beginPath(); g.moveTo(Math.round(px) + 0.5, ust); g.lineTo(Math.round(px) + 0.5, ust + ph); g.stroke();
      g.fillStyle = VURGU;
      g.strokeStyle = '#fff';
      g.lineWidth = 2;
      g.beginPath(); g.arc(px, py, 4.5, 0, Math.PI * 2); g.fill(); g.stroke();
      const vb = Math.abs(vs[lo]) >= 100 ? 1 : Math.abs(vs[lo]) >= 10 ? 2 : 3;
      this.ipucu.hidden = false;
      this.ipucu.innerHTML = '';
      this.ipucu.append(el('b', {}, `${sayi(vs[lo], vb)} ${birim}`.trim()), el('span', {}, `t = ${sayi(ts[lo], 3)} s`));
      const sagda = px > W * 0.62;
      this.ipucu.style.left = `${sagda ? px - 10 : px + 10}px`;
      this.ipucu.style.top = `${Math.max(4, Math.min(H - 44, py - 22))}px`;
      this.ipucu.style.transform = sagda ? 'translateX(-100%)' : 'none';
    } else {
      this.ipucu.hidden = true;
    }
  }
}

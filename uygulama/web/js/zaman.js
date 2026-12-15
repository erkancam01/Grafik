// Kare kaydı (geri sarma için bellekte) ve alt kontrol şeridi: oynat, sıfırla, adım,
// zaman çizelgesi, hassasiyet, yerçekimi.
import { olay, durum, el, sayi, calisiyor, modelVar } from './ortak.js';
import { ikon } from './ikonlar.js';

const AZAMI_KARE = 20000;
const AZAMI_BAYT = 320 * 1024 * 1024;

/** Sunucu karesini bellekte az yer kaplayan biçime çevirir. */
function sikistir(m, sira) {
  const bodies = m.bodies || {};
  for (const id in bodies) if (!sira.has(id)) sira.set(id, sira.size);
  const b = new Float32Array(sira.size * 7).fill(NaN);
  for (const id in bodies) {
    const v = bodies[id];
    if (!v || v.length < 7) continue;
    const o = sira.get(id) * 7;
    for (let i = 0; i < 7; i++) b[o + i] = v[i];
  }
  let bayt = b.byteLength + 160;
  const s = {};
  for (const id in m.springs || {}) {
    const y = m.springs[id];
    const pts = y.pts || [];
    const p = new Float32Array(pts.length * 3);
    for (let i = 0; i < pts.length; i++) {
      const q = pts[i];
      p[i * 3] = q[0]; p[i * 3 + 1] = q[1]; p[i * 3 + 2] = q[2];
    }
    s[id] = { p, r: y.radius, length: y.length, inner_d: y.inner_d, outer_d: y.outer_d, force: y.force };
    bayt += p.byteLength + 96;
  }
  return {
    t: Number(m.time) || 0, adim: m.step ?? 0, rtf: m.rtf ?? null, temas: m.contacts ?? null,
    b, sira, s, d: m.drivers || {}, bayt,
  };
}

export class Kayit {
  constructor() {
    this.nesil = 0;
    this.temizle();
  }

  temizle() {
    this.kareler = [];
    this.sira = new Map();
    this.bayt = 0;
    this.nesil++;
    olay.emit('kayit:temizlendi');
  }

  get son() { return this.kareler[this.kareler.length - 1] || null; }

  ekle(m) {
    const son = this.son;
    const t = Number(m.time) || 0;
    // zaman geri gittiyse (sıfırlama / yeniden kurma) yeni kayıt başlar
    if (son && t < son.t - 1e-9) this.temizle();
    const k = sikistir(m, this.sira);
    const once = this.son;
    if (once && Math.abs(t - once.t) < 1e-12 && k.adim === once.adim) {
      this.bayt -= once.bayt;
      this.kareler[this.kareler.length - 1] = k;
    } else {
      this.kareler.push(k);
    }
    this.bayt += k.bayt;
    if (this.kareler.length > AZAMI_KARE || this.bayt > AZAMI_BAYT) {
      const at = Math.max(1, Math.floor(this.kareler.length * 0.1));
      for (let i = 0; i < at; i++) this.bayt -= this.kareler[i].bayt;
      this.kareler.splice(0, at);
      olay.emit('kayit:kirpildi', at);
    }
    return k;
  }

  /** t zamanına en yakın karenin indeksi. */
  indeks(t) {
    const k = this.kareler;
    if (!k.length) return -1;
    let lo = 0, hi = k.length - 1;
    while (lo < hi) {
      const m = (lo + hi) >> 1;
      if (k[m].t < t) lo = m + 1; else hi = m;
    }
    if (lo > 0 && Math.abs(k[lo - 1].t - t) < Math.abs(k[lo].t - t)) lo--;
    return lo;
  }
}

export class Zaman {
  constructor(kok, baglanti, kayit, sahne) {
    this.kok = kok;
    this.bag = baglanti;
    this.kayit = kayit;
    this.sahne = sahne;
    this.gosterilen = -1; // kayıttan gösterilen indeks (canlı değilken)
    this.bekleyenKare = null;
    this._kur();
    olay.on('sunucu-durumu', () => this.durumGuncelle());
    olay.on('model', () => this.ayarlariYukle());
    olay.on('kayit:temizlendi', () => {
      this.gosterilen = -1;
      if (!durum.canli) { durum.canli = true; olay.emit('canli', true); }
      this.cizelgeGuncelle();
    });
    olay.on('kayit:kirpildi', (n) => { if (this.gosterilen >= 0) this.gosterilen = Math.max(0, this.gosterilen - n); });
    olay.on('sahne:tik', () => this._tik());
    this.durumGuncelle();
  }

  _kur() {
    const k = this.kok;
    this.btnOynat = el('button', { class: 'dugme oynat-dugme', title: 'Oynat (Boşluk)', 'aria-label': 'Oynat', onclick: () => this.oynatDuraklat() });
    this.btnSifirla = el('button', { class: 'dugme ikon-dugme', title: 'Sıfırla: başlangıç konumuna dön (t = 0)', 'aria-label': 'Sıfırla', html: ikon.sifirla, onclick: () => this.bag.gonder({ t: 'reset' }) });
    this.btnAdim = el('button', { class: 'dugme ikon-dugme', title: 'Tek adım ilerlet (duraklatılmışken)', 'aria-label': 'Adım', html: ikon.adim, onclick: () => { this.canliyaDon(); this.bag.gonder({ t: 'step' }); } });
    this.zamanYazi = el('div', { class: 'zaman-deger', title: 'Benzetim zamanı (saniye)' }, '0,000 s');
    this.rtfYazi = el('div', { class: 'zaman-alt', title: 'Gerçek zaman oranı: 1 = gerçek hızda, 0,5 = yarı hızda' }, '—');
    this.kaydirici = el('input', { type: 'range', min: '0', max: '0', step: '1', value: '0', class: 'cizelge-kaydirici', 'aria-label': 'Zaman çizelgesi', title: 'Zaman çizelgesi: kaydedilen kareler arasında ileri geri gidin' });
    this.kaydirici.addEventListener('input', () => this.kareyeGit(Number(this.kaydirici.value)));
    this.canliBtn = el('button', { class: 'canli-dugme', title: 'Canlı görünüme dön', onclick: () => this.canliyaDon() },
      el('span', { class: 'canli-nokta', html: ikon.canli }), el('span', { class: 'canli-yazi' }, 'Canlı'));
    this.cizelgeBilgi = el('div', { class: 'cizelge-bilgi' }, 'Kayıt yok');

    this.hassasiyet = el('input', { type: 'range', min: '0', max: '100', step: '1', value: '50', class: 'hassasiyet-kaydirici', 'aria-label': 'Hassasiyet',
      title: 'Hassasiyet: solda kaba ve hızlı (elle kurcalamak için), sağda ince ve yavaş (daha doğru sonuç). Değiştirince model yeniden kurulur.' });
    this.hassasiyetDeger = el('span', { class: 'hassasiyet-deger' }, '50');
    this.hassasiyet.addEventListener('input', () => this._hassasiyetYaz(this.hassasiyet.value));
    this.hassasiyet.addEventListener('change', () => {
      const v = Number(this.hassasiyet.value);
      durum.ayar.precision = v;
      this.bag.gonder({ t: 'precision', value: v });
    });

    this.yercekimi = el('input', { type: 'checkbox', class: 'anahtar-girdi', checked: true, 'aria-label': 'Yerçekimi' });
    this.yercekimi.addEventListener('change', () => {
      durum.ayar.gravity = this.yercekimi.checked;
      this.bag.gonder({ t: 'gravity', on: this.yercekimi.checked });
    });

    this.btnGrafik = el('button', { class: 'dugme grafik-dugme', title: 'Grafik çekmecesini aç/kapat: ölçülen değerleri zamana göre çizer', onclick: () => olay.emit('grafik:degistir') },
      el('span', { html: ikon.grafik }), el('span', {}, 'Grafik'));

    this._hassasiyetYaz(50);
    k.append(
      el('div', { class: 'dok-grup dok-oynatma' }, this.btnOynat, this.btnSifirla, this.btnAdim),
      el('div', { class: 'dok-grup dok-zaman' }, this.zamanYazi, this.rtfYazi),
      el('div', { class: 'dok-grup dok-cizelge' },
        el('div', { class: 'cizelge-ust' }, this.cizelgeBilgi, this.canliBtn),
        this.kaydirici),
      el('div', { class: 'dok-grup dok-hassasiyet' },
        el('div', { class: 'hassasiyet-ust' },
          el('span', { class: 'etiket', title: this.hassasiyet.title }, 'Hassasiyet'), this.hassasiyetDeger),
        this.hassasiyet,
        el('div', { class: 'hassasiyet-uclar' }, el('span', {}, 'Kaba · hızlı'), el('span', {}, 'İnce · yavaş'))),
      el('label', { class: 'dok-grup dok-anahtar', title: 'Yerçekimi: açıkken parçalar aşağı (−Y) doğru çekilir' },
        el('span', { class: 'anahtar-ikon', html: ikon.yercekimi }),
        el('span', { class: 'etiket' }, 'Yerçekimi'), this.yercekimi, el('span', { class: 'anahtar', 'aria-hidden': 'true' })),
      el('div', { class: 'dok-grup' }, this.btnGrafik),
    );
  }

  ayarlariYukle() {
    const a = durum.ayar;
    if (document.activeElement !== this.hassasiyet) this._hassasiyetYaz(a.precision ?? 50);
    this.yercekimi.checked = a.gravity !== false;
    this.durumGuncelle();
  }

  _hassasiyetYaz(v) {
    this.hassasiyet.value = String(v);
    this.hassasiyetDeger.textContent = String(v);
    this.hassasiyet.style.setProperty('--dolu', `${v}%`);
  }

  durumGuncelle() {
    const st = durum.sunucu.state;
    const var_ = modelVar() && st !== 'building' && st !== 'idle';
    const cal = st === 'running';
    this.btnOynat.innerHTML = `${cal ? ikon.duraklat : ikon.oynat}<span>${cal ? 'Duraklat' : 'Oynat'}</span>`;
    this.btnOynat.title = cal ? 'Duraklat (Boşluk)' : 'Oynat (Boşluk)';
    this.btnOynat.setAttribute('aria-label', cal ? 'Duraklat' : 'Oynat');
    this.btnOynat.classList.toggle('calisiyor', cal);
    this.btnOynat.disabled = !var_;
    this.btnSifirla.disabled = !var_;
    this.btnAdim.disabled = !var_ || cal;
    this.hassasiyet.disabled = !modelVar() || st === 'building';
    this.yercekimi.disabled = !modelVar();
    this.kaydirici.disabled = !modelVar() || this.kayit.kareler.length < 2;
    this.kok.classList.toggle('pasif', !modelVar());
    this.cizelgeGuncelle();
  }

  oynatDuraklat() {
    if (!modelVar() || durum.sunucu.state === 'building') return;
    if (calisiyor()) {
      this.bag.gonder({ t: 'pause' });
    } else {
      this.canliyaDon();
      this.bag.gonder({ t: 'play' });
    }
  }

  // ------------------------------------------------------------ kareler
  kareGeldi(m) {
    const k = this.kayit.ekle(m);
    if (durum.canli) this.bekleyenKare = k;
    this._cizelgeKirli = true;
    return k;
  }

  _tik() {
    if (this.bekleyenKare) {
      const k = this.bekleyenKare;
      this.bekleyenKare = null;
      this.goster(k);
    }
    if (this._cizelgeKirli) {
      this._cizelgeKirli = false;
      this.cizelgeGuncelle();
    }
  }

  goster(k) {
    durum.kare = k;
    this.sahne.kareUygula(k);
    this._zamanYaz(k);
    olay.emit('kare:gosterildi', k);
  }

  /** Son kareyi yeniden uygular (ör. model yüklendikten sonra). */
  yenidenGoster() {
    const k = durum.canli ? this.kayit.son : this.kayit.kareler[this.gosterilen] || this.kayit.son;
    if (k) this.goster(k);
    else { durum.kare = null; this.sahne.kareUygula(null); this._zamanYaz(null); }
  }

  kareyeGit(i) {
    const n = this.kayit.kareler.length;
    if (!n) return;
    i = Math.max(0, Math.min(n - 1, i));
    if (calisiyor()) this.bag.gonder({ t: 'pause' });
    durum.canli = false;
    this.gosterilen = i;
    this.bekleyenKare = null;
    this.goster(this.kayit.kareler[i]);
    this.cizelgeGuncelle();
    olay.emit('canli', false);
  }

  zamanaGit(t) { this.kareyeGit(this.kayit.indeks(t)); }

  adimla(d) {
    const n = this.kayit.kareler.length;
    if (!n) return;
    const su = durum.canli ? n - 1 : this.gosterilen;
    this.kareyeGit(su + d);
  }

  canliyaDon() {
    if (durum.canli) return;
    durum.canli = true;
    this.gosterilen = -1;
    const son = this.kayit.son;
    if (son) this.goster(son);
    this.cizelgeGuncelle();
    olay.emit('canli', true);
  }

  _zamanYaz(k) {
    this.zamanYazi.textContent = `${sayi(k ? k.t : 0, 3)} s`;
    if (!k) { this.rtfYazi.textContent = '—'; return; }
    if (!durum.canli) {
      this.rtfYazi.textContent = 'kayıttan gösteriliyor';
      this.rtfYazi.classList.add('kayittan');
    } else {
      this.rtfYazi.classList.remove('kayittan');
      this.rtfYazi.textContent = k.rtf != null ? `× ${sayi(k.rtf, 2)} gerçek zaman` : '—';
    }
  }

  cizelgeGuncelle() {
    const n = this.kayit.kareler.length;
    this.kaydirici.max = String(Math.max(0, n - 1));
    const i = durum.canli ? n - 1 : this.gosterilen;
    this.kaydirici.value = String(Math.max(0, i));
    const oran = n > 1 ? (Math.max(0, i) / (n - 1)) * 100 : 0;
    this.kaydirici.style.setProperty('--dolu', `${oran}%`);
    this.kaydirici.disabled = !modelVar() || n < 2;
    const cal = calisiyor();
    this.canliBtn.classList.toggle('aktif', durum.canli);
    this.canliBtn.classList.toggle('kayit', durum.canli && cal);
    this.canliBtn.disabled = durum.canli;
    this.canliBtn.querySelector('.canli-yazi').textContent = durum.canli ? (cal ? 'Canlı' : 'Son kare') : 'Canlıya dön';
    this.canliBtn.title = durum.canli ? 'Son gelen kare gösteriliyor' : 'Kayıttan çık, son kareye dön';
    if (!n) {
      this.cizelgeBilgi.textContent = modelVar() ? 'Kayıt yok — oynatınca kaydedilir' : 'Kayıt yok';
    } else {
      const sonT = this.kayit.son.t, ilkT = this.kayit.kareler[0].t;
      const sure = `${sayi(ilkT, 2)}–${sayi(sonT, 2)} s`;
      this.cizelgeBilgi.textContent = durum.canli
        ? `Kayıt: ${sure} · ${n.toLocaleString('tr-TR')} kare`
        : `Kare ${(i + 1).toLocaleString('tr-TR')} / ${n.toLocaleString('tr-TR')} · ${sure}`;
    }
  }
}

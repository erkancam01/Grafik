// Araç kipleri ve 3B görünümdeki fare etkileşimi: seç, elle çek, motor ekle, kuvvet ekle, ölç.
import * as THREE from 'three';
import { olay, durum, el, toast, calisiyor, modelVar, ROL } from './ortak.js';
import { ikon } from './ikonlar.js';
import { isaretCizgisi } from './olcum.js';

export const ARACLAR = [
  { k: 'sec', ad: 'Seç', ikon: 'sec', tus: 'Esc', ipucu: 'Seç: parçaya tıklayarak seçin, ayrıntıları sağda görün.' },
  { k: 'elle', ad: 'Elle çek', ikon: 'elle', ipucu: 'Elle çek: bir parçayı farenin sol tuşuyla tutup sürükleyin. Simülasyon çalışırken parça imleci izler.',
    yardim: 'Bir parçayı tutup sürükleyin — mekanizma ilişkiler ve temasla birlikte tepki verir.' },
  { k: 'motor', ad: 'Motor ekle', ikon: 'motor', ipucu: 'Motor ekle: döndürmek istediğiniz parçaya tıklayın (30 dev/dk ile başlar).',
    yardim: 'Döndürülecek parçaya tıklayın. Mafsalı varsa motor onun eksenine yerleşir.' },
  { k: 'kuvvet', ad: 'Kuvvet ekle', ikon: 'kuvvet', ipucu: 'Kuvvet ekle: bir yüzeye tıklayın; 5 N kuvvet yüzeye dik, parçanın içine doğru iter.',
    yardim: 'Kuvvetin uygulanacağı yüze tıklayın — yüzeye dik, içe doğru 5 N ile başlar.' },
  { k: 'olc', ad: 'Ölç', ikon: 'olc', ipucu: 'Ölç: parçalar üzerinde iki noktaya tıklayın; aradaki mesafe hareket boyunca canlı ölçülür.',
    yardim: 'Ölçmek için birinci noktaya tıklayın.' },
];

export class Araclar {
  constructor(kap, sahne, baglanti, olcum, islemler) {
    this.kap = kap;
    this.sahne = sahne;
    this.bag = baglanti;
    this.olcum = olcum;
    this.islem = islemler; // { surucuEkle(d), sec(id) }
    this.fare = null;
    this.fareDegisti = false;
    this.basma = null;
    this.surukleme = null;
    this.sonGonderim = 0;
    this._paletKur();
    this._olaylar();
    olay.on('sahne:tik', () => this._tik());
    olay.on('sahne:oncesi', () => this._surukleCiz());
    olay.on('model', () => { if (this.surukleme) this._surukleBitir(); });
    this.sec('sec');
  }

  // ------------------------------------------------------------ palet
  _paletKur() {
    this.palet = el('div', { class: 'arac-paleti', role: 'toolbar', 'aria-label': 'Araçlar' });
    this.dugmeler = new Map();
    for (const a of ARACLAR) {
      const d = el('button', { class: 'arac', title: a.ipucu, 'aria-label': a.ad, dataset: { arac: a.k }, onclick: () => this.sec(a.k) },
        el('span', { html: ikon[a.ikon] }), el('span', { class: 'arac-ad' }, a.ad));
      this.dugmeler.set(a.k, d);
      this.palet.append(d);
    }
    this.palet.append(el('div', { class: 'arac-ayrac' }));
    this.palet.append(el('button', { class: 'arac', title: 'Sığdır: modelin tamamını görünüme sığdır (F)', 'aria-label': 'Sığdır', onclick: () => this.sahne.sigdir(true) },
      el('span', { html: ikon.sigdir }), el('span', { class: 'arac-ad' }, 'Sığdır')));
    this.palet.append(el('button', { class: 'arac', title: 'İzometrik görünüm', 'aria-label': 'İzometrik', onclick: () => this.sahne.izometrik() },
      el('span', { html: ikon.izometrik }), el('span', { class: 'arac-ad' }, 'İzometrik')));
    this.kap.append(this.palet);

    this.yardim = el('div', { class: 'arac-yardim', hidden: true },
      el('span', { class: 'arac-yardim-ikon' }), el('span', { class: 'arac-yardim-metin' }),
      el('button', { class: 'arac-yardim-kapat', title: 'Aracı kapat (Esc)', onclick: () => this.sec('sec') }, 'Esc'));
    this.kap.append(this.yardim);

    this.imlecEtiket = el('div', { class: 'imlec-etiket', hidden: true });
    this.kap.append(this.imlecEtiket);
  }

  sec(k) {
    if (this.surukleme) this._surukleBitir();
    this.olcum.geciciTemizle();
    this.olcuA = null;
    durum.arac = k;
    for (const [ad, d] of this.dugmeler) {
      d.classList.toggle('aktif', ad === k);
      d.setAttribute('aria-pressed', ad === k ? 'true' : 'false');
    }
    const a = ARACLAR.find((x) => x.k === k);
    if (a?.yardim) {
      this.yardim.hidden = false;
      this.yardim.dataset.arac = k;
      this.yardim.querySelector('.arac-yardim-ikon').innerHTML = ikon[a.ikon];
      this._yardimYaz(a.yardim);
    } else {
      this.yardim.hidden = true;
    }
    this.kap.dataset.arac = k;
    this._imlec(null);
    olay.emit('arac', k);
  }

  _yardimYaz(metin) { this.yardim.querySelector('.arac-yardim-metin').textContent = metin; }

  // ------------------------------------------------------------ fare
  _tuval(e) { return e.target === this.sahne.renderer.domElement; }

  _olaylar() {
    const k = this.kap;
    k.addEventListener('pointerdown', (e) => this._bas(e), true);
    k.addEventListener('pointermove', (e) => this._hareket(e), true);
    k.addEventListener('pointerup', (e) => this._birak(e), true);
    k.addEventListener('pointercancel', () => { if (this.surukleme) this._surukleBitir(); this.basma = null; }, true);
    k.addEventListener('lostpointercapture', () => { if (this.surukleme) this._surukleBitir(); });
    k.addEventListener('pointerleave', () => { this.fare = null; this.fareDegisti = true; });
    k.addEventListener('contextmenu', (e) => e.preventDefault());
  }

  _bas(e) {
    if (!this._tuval(e) || !modelVar()) return;
    this.basma = { x: e.clientX, y: e.clientY, dugme: e.button };
    if (e.button !== 0 || durum.arac !== 'elle') return;
    const h = this.sahne.sec(e.clientX, e.clientY);
    if (!h) return;
    const rol = durum.parcalar.get(h.id)?.role;
    if (rol === 'fixed') {
      toast('Sabit parçalar sürüklenemez. Rolünü “Hareketli” yaparak serbest bırakabilirsiniz.', 'warn');
      return;
    }
    e.stopPropagation(); // döndürmeyi başlatma
    e.preventDefault();
    this._surukleBasla(h, e);
  }

  _hareket(e) {
    this.fare = { x: e.clientX, y: e.clientY, tuval: this._tuval(e) || !!this.surukleme };
    this.fareDegisti = true;
    if (this.surukleme) {
      const isin = this.sahne.isin(e.clientX, e.clientY);
      const h = new THREE.Vector3();
      if (isin.intersectPlane(this.surukleme.duzlem, h)) {
        this.surukleme.hedef.copy(h);
        this.surukleme.gonderilecek = true;
        this.sahne.ciz();
      }
    }
  }

  _birak(e) {
    if (this.surukleme) {
      this._surukleBitir();
      this.basma = null;
      return;
    }
    const b = this.basma;
    this.basma = null;
    if (!b || b.dugme !== 0 || !this._tuval(e)) return;
    if (Math.hypot(e.clientX - b.x, e.clientY - b.y) > 5) return; // döndürme sürüklemesiydi
    this._tikla(e.clientX, e.clientY);
  }

  _tikla(x, y) {
    const h = this.sahne.sec(x, y);
    const arac = durum.arac;
    if (arac === 'sec' || arac === 'elle') {
      this.islem.sec(h ? h.id : null);
      return;
    }
    if (!h) return;
    const parca = durum.parcalar.get(h.id);
    if (arac === 'motor') {
      this._motorEkle(h, parca);
      this.sec('sec');
    } else if (arac === 'kuvvet') {
      const d = {
        kind: 'force', part: h.id, joint: null,
        point: h.nokta.toArray(), dir: h.normal.clone().negate().toArray(),
        mode: 'force', value: 5, enabled: true, label: `Kuvvet ${this._sayi('force')}`,
      };
      this.islem.surucuEkle(d);
      this.islem.sec(h.id);
      this.sec('sec');
    } else if (arac === 'olc') {
      const u = this.olcum.yerelNokta(h.id, h.nokta);
      if (!u) return;
      if (!this.olcuA) {
        this.olcuA = u;
        this.olcum.ilkNokta(u);
        this._yardimYaz(`İkinci noktaya tıklayın (${parca?.name || ''} üzerinde birinci nokta seçildi).`);
      } else {
        const o = this.olcum.ekle(this.olcuA, u);
        this.olcuA = null;
        toast(`${o.ad} eklendi: ${this.olcum.aciklama(o).split(': ')[1]}`, 'ok');
        this.sec('sec');
      }
    }
  }

  _sayi(tur) {
    return durum.suruculer.filter((d) => d.kind === tur).length + 1;
  }

  _motorEkle(h, parca) {
    const eklem = motorEklemi(h.id);
    const d = {
      kind: 'motor', part: h.id, joint: eklem ? eklem.id : null,
      point: eklem?.origin || h.nokta.toArray(),
      dir: eklem?.axis || h.normal.toArray(),
      mode: 'speed', value: 30, enabled: true, label: `Motor ${this._sayi('motor')}`,
    };
    this.islem.surucuEkle(d);
    this.islem.sec(h.id);
    if (!eklem && parca) toast(`${parca.name} için mafsal bulunamadı; motor tıklanan yüzün normali çevresinde döndürür.`, 'info');
  }

  // ------------------------------------------------------------ sürükleme
  _surukleBasla(h, e) {
    const p = this.sahne.parcalar.get(h.id);
    const kamYon = new THREE.Vector3();
    this.sahne.camera.getWorldDirection(kamYon);
    const cizgi = isaretCizgisi(new THREE.Color('#2563eb'), 10);
    this.sahne.isaretGrup.add(cizgi.grup);
    this.surukleme = {
      id: h.id,
      yerel: p.grup.worldToLocal(h.nokta.clone()),
      duzlem: new THREE.Plane().setFromNormalAndCoplanarPoint(kamYon, h.nokta),
      hedef: h.nokta.clone(),
      gonderilecek: false,
      cizgi,
      pointerId: e.pointerId,
    };
    try { this.kap.setPointerCapture(e.pointerId); } catch { /* yoksay */ }
    this.sahne.controls.enabled = false;
    olay.emit('canliya-don');
    this.bag.gonder({ t: 'drag_start', part: h.id, point: h.nokta.toArray() });
    if (!calisiyor()) {
      this.bag.gonder({ t: 'play' });
      toast('Elle çekmek için simülasyon başlatıldı.', 'info', 2600);
    }
    this.kap.classList.add('surukleniyor');
    this.islem.sec(h.id);
  }

  _surukleBitir() {
    const s = this.surukleme;
    if (!s) return;
    this.surukleme = null;
    this.bag.gonder({ t: 'drag_end' });
    this.sahne.isaretGrup.remove(s.cizgi.grup);
    s.cizgi.dispose();
    try { this.kap.releasePointerCapture(s.pointerId); } catch { /* yoksay */ }
    this.sahne.controls.enabled = true;
    this.kap.classList.remove('surukleniyor');
    this.sahne.ciz();
  }

  _surukleCiz() {
    const s = this.surukleme;
    if (!s) return;
    const p = this.sahne.parcalar.get(s.id);
    if (!p) return;
    const tut = s.yerel.clone().applyMatrix4(p.grup.matrixWorld);
    s.cizgi.ayarla(tut, s.hedef);
  }

  // ------------------------------------------------------------ her çizim karesi
  _tik() {
    const s = this.surukleme;
    if (s && s.gonderilecek) {
      const simdi = performance.now();
      if (simdi - this.sonGonderim > 15) {
        s.gonderilecek = false;
        this.sonGonderim = simdi;
        this.bag.gonder({ t: 'drag_move', target: s.hedef.toArray() });
      }
    }
    if (s) { this.sahne.ciz(); return; }
    if (!this.fareDegisti) return;
    this.fareDegisti = false;
    const f = this.fare;
    let h = null;
    if (f && f.tuval && modelVar() && !(this.basma && this.basma.dugme !== undefined)) h = this.sahne.sec(f.x, f.y);
    const id = h ? h.id : null;
    if (id !== durum.uzerinde) {
      durum.uzerinde = id;
      olay.emit('uzerinde', id);
    }
    if (durum.arac === 'olc' && this.olcuA) this.olcum.geciciImlec(h ? h.nokta : null);
    this._imlec(h, f);
  }

  _imlec(h, f) {
    const arac = durum.arac;
    let c = '';
    if (h) {
      const rol = durum.parcalar.get(h.id)?.role;
      if (arac === 'sec') c = 'pointer';
      else if (arac === 'elle') c = rol === 'fixed' ? 'not-allowed' : 'grab';
      else c = 'crosshair';
    } else if (arac !== 'sec' && arac !== 'elle') c = 'crosshair';
    this.sahne.renderer.domElement.style.cursor = c;
    if (h && f) {
      const p = durum.parcalar.get(h.id);
      const r = this.kap.getBoundingClientRect();
      this.imlecEtiket.hidden = false;
      this.imlecEtiket.innerHTML = '';
      this.imlecEtiket.append(el('span', { class: `rol-nokta rol-${p?.role}` }), el('b', {}, p?.name || h.id), el('span', { class: 'soluk' }, ROL[p?.role]?.ad || ''));
      this.imlecEtiket.style.transform = `translate(${f.x - r.left + 14}px, ${f.y - r.top + 16}px)`;
    } else {
      this.imlecEtiket.hidden = true;
    }
  }
}

/** Motor için parçanın en uygun döner mafsalı: tercihen zemine/sabit parçaya bağlı olan. */
export function motorEklemi(parcaId) {
  const adaylar = (durum.eklemler || []).filter((j) => (j.a === parcaId || j.b === parcaId)
    && ['revolute', 'cylindrical'].includes(j.kind) && Array.isArray(j.axis));
  const puan = (j) => {
    const diger = j.a === parcaId ? j.b : j.a;
    if (diger == null) return 0;
    const rol = durum.parcalar.get(diger)?.role;
    if (rol === 'fixed') return 1;
    const digerEklemleri = (durum.eklemler || []).filter((x) => (x.a === diger || x.b === diger) && x.kind === 'fixed');
    return digerEklemleri.length ? 2 : 3;
  };
  adaylar.sort((x, y) => puan(x) - puan(y));
  return adaylar[0] || null;
}

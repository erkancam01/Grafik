// Sağ panel: seçili parçanın özellikleri (rol, yay ölçüleri, anlık değerler, mafsallar),
// sürücüler, ölçüler ve uyarılar.
import { olay, durum, el, ROLLER, ROL, yayMi, MALZEMELER, sayi, sayiOku, mm, akilli, renkCss, geciktir, EKLEM_TURU, dosyaAdi } from './ortak.js';
import { ikon } from './ikonlar.js';

const KAYNAK = { sw: "SOLIDWORKS'ten", mesh_fit: 'Geometriden tahmin', user: 'Sizin girdiğiniz' };

/** Yay alanları: anahtar, etiket, birim, metre mi (mm gösterilir), ipucu */
const ALANLAR = {
  wire_d: { ad: 'Tel çapı', birim: 'mm', m: true, ipucu: 'Yay telinin çapı' },
  mean_d: { ad: 'Ortalama çap', birim: 'mm', m: true, ipucu: 'Sarımların ortalama çapı (iç çap + tel çapı)' },
  turns: { ad: 'Sarım sayısı', birim: '', m: false, ipucu: 'Aktif (esneyen) sarım sayısı' },
  free_length: { ad: 'Serbest boy', birim: 'mm', m: true, ipucu: 'Yük yokken yayın boyu' },
  thickness: { ad: 'Kalınlık', birim: 'mm', m: true, ipucu: 'Sac şeridin kalınlığı' },
  width: { ad: 'Genişlik', birim: 'mm', m: true, ipucu: 'Sac şeridin genişliği' },
};

function yayAlanlari(rol, prm) {
  if (rol === 'coil_spring') return ['wire_d', 'mean_d', 'turns', 'free_length'];
  if (rol === 'leaf_spring') return ['thickness', 'width', 'free_length'];
  const a = ['wire_d'];
  if (prm?.mean_d != null) a.push('mean_d');
  if (prm?.turns != null) a.push('turns');
  return a;
}

export class PanelOzellik {
  constructor(kok, islemler, olcum) {
    this.kok = kok;
    this.islem = islemler; // { rolDegistir, sec, yayGonder, surucuGuncelle, surucuSil, grafikGoster, aracSec, vurgula }
    this.olcum = olcum;
    this.canliAlan = [];
    this.sonCanli = 0;
    this._kur();
    olay.on('model', () => { this.ozellikCiz(); this.suruculeriCiz(); this.uyarilariCiz(); });
    olay.on('secim', () => this.ozellikCiz());
    olay.on('suruculer', () => this.suruculeriCiz());
    olay.on('olcumler', () => this.olculeriCiz());
    olay.on('kare:gosterildi', () => this._canliGuncelle());
  }

  _kur() {
    this.ozellikKart = el('section', { class: 'kart ozellik-kart' });
    this.surucuKart = el('section', { class: 'kart' });
    this.olcuKart = el('section', { class: 'kart' });
    this.uyariKart = el('section', { class: 'kart uyari-kart', hidden: true });
    this.kok.append(
      el('div', { class: 'panel-baslik' }, el('h2', {}, 'Özellikler')),
      el('div', { class: 'sag-kaydir' }, this.ozellikKart, this.surucuKart, this.olcuKart, this.uyariKart),
    );
    this.ozellikCiz();
    this.suruculeriCiz();
    this.olculeriCiz();
  }

  // ------------------------------------------------------------ özellikler
  ozellikCiz() {
    const k = this.ozellikKart;
    // bir alanı düzenlerken yeniden çizme: yalnızca salt-okunur alanları tazele
    if (k.contains(document.activeElement) && document.activeElement.matches('input[type=text]') && this._ciziliId === durum.secili) {
      this._kSabitiYaz();
      this._bekleyenCizim = true;
      return;
    }
    this._bekleyenCizim = false;
    this._ciziliId = durum.secili;
    k.innerHTML = '';
    this.canliAlan = [];
    const p = durum.secili ? durum.parcalar.get(durum.secili) : null;
    if (!durum.model) {
      k.append(el('div', { class: 'kart-bos' }, el('span', { class: 'bos-ikon', html: ikon.parca }),
        el('div', {}, 'Model açılınca, seçtiğiniz parçanın ayrıntıları burada görünür.')));
      return;
    }
    if (!p) {
      k.append(el('div', { class: 'kart-bos' }, el('span', { class: 'bos-ikon', html: ikon.sec }),
        el('div', {}, el('b', {}, 'Bir parça seçin'), el('br'), 'Soldaki listeden ya da 3B görünümde bir parçaya tıklayın.')));
      return;
    }
    // başlık
    k.append(el('div', { class: 'secili-baslik' },
      el('span', { class: 'renk-nokta buyuk', style: { background: renkCss(p.color) } }),
      el('div', { class: 'secili-ad-kutu' },
        el('div', { class: 'secili-ad', title: p.name }, p.name),
        el('div', { class: 'secili-dosya', title: p.file || '' }, dosyaAdi(p.file) || '—')),
      el('button', { class: 'ikon-dugme kucuk', title: 'Seçimi bırak (Esc)', 'aria-label': 'Seçimi bırak', html: ikon.kapat, onclick: () => this.islem.sec(null) })));

    // rol
    const rolIzgara = el('div', { class: 'rol-izgara', role: 'radiogroup', 'aria-label': 'Rol' });
    for (const r of ROLLER) {
      const b = el('button', {
        class: `rol-kart rol-${r.k}${r.k === p.role ? ' aktif' : ''}`, role: 'radio', 'aria-checked': r.k === p.role ? 'true' : 'false',
        title: `${r.ad}: ${r.ipucu}${r.k === p.auto_role ? '\n(Otomatik önerilen rol)' : ''}`,
        onclick: () => { if (r.k !== p.role) { b.classList.add('bekliyor'); this.islem.rolDegistir(p.id, r.k); } },
      }, el('span', { class: `rol-nokta rol-${r.k}` }), el('span', { class: 'rol-kart-ad' }, r.kisa), r.k === p.auto_role ? el('span', { class: 'oneri-yildiz', title: 'Önerilen rol' }) : null);
      rolIzgara.append(b);
    }
    k.append(el('div', { class: 'alan-grup' },
      el('div', { class: 'alan-baslik' }, 'Rol'),
      rolIzgara,
      p.role_reason ? el('div', { class: 'oneri-notu', title: 'Çekirdeğin bu parça için önerisi ve nedeni' },
        el('span', { html: ikon.bilgi }),
        el('span', {}, `Öneri: `, el('b', {}, ROL[p.auto_role]?.ad || p.auto_role || '—'), ` — ${p.role_reason}`)) : null));

    // yay
    if (yayMi(p.role)) k.append(this._yayBolumu(p));

    // mafsallar
    const eklemler = (durum.eklemler || []).filter((j) => j.a === p.id || j.b === p.id);
    const ad = (id) => (id == null ? 'Zemin' : durum.parcalar.get(id)?.name || id);
    const ekl = el('div', { class: 'alan-grup' }, el('div', { class: 'alan-baslik' }, 'Mafsallar', el('span', { class: 'sayac' }, String(eklemler.length))));
    if (!eklemler.length) ekl.append(el('div', { class: 'soluk kucuk-yazi' }, 'Bu parça hiçbir mafsala bağlı değil; yalnızca temasla etkileşir.'));
    for (const j of eklemler) {
      const diger = j.a === p.id ? j.b : j.a;
      const li = el('div', { class: 'mini-eklem', title: j.label },
        el('span', { class: `eklem-rozet eklem-${j.kind}` }, EKLEM_TURU[j.kind] || j.kind),
        el('span', { class: 'mini-eklem-ad' }, '↔ ', ad(diger)));
      li.addEventListener('pointerenter', () => this.islem.vurgula([diger].filter(Boolean)));
      li.addEventListener('pointerleave', () => this.islem.vurgula([]));
      if (diger) li.addEventListener('click', () => this.islem.sec(diger));
      ekl.append(li);
    }
    k.append(ekl);

    // hızlı eylemler
    k.append(el('div', { class: 'hizli-eylemler' },
      el('button', { class: 'dugme ikincil kucuk', title: 'Motor ekle aracını aç; sonra döndürülecek parçaya tıklayın', onclick: () => this.islem.aracSec('motor') }, el('span', { html: ikon.motor }), 'Motor ekle'),
      el('button', { class: 'dugme ikincil kucuk', title: 'Kuvvet ekle aracını aç; sonra bir yüze tıklayın', onclick: () => this.islem.aracSec('kuvvet') }, el('span', { html: ikon.kuvvet }), 'Kuvvet ekle')));
    this._canliGuncelle(true);
  }

  _yayBolumu(p) {
    const prm = p.spring || {};
    const kap = el('div', { class: 'alan-grup yay-bolumu' });
    kap.append(el('div', { class: 'alan-baslik' }, 'Yay ölçüleri',
      prm.source ? el('span', { class: 'kaynak-rozet', title: 'Değerlerin kaynağı' }, KAYNAK[prm.source] || prm.source) : null));
    const form = el('div', { class: 'form-izgara' });
    const girdiler = {};
    const gonder = geciktir(() => {
      const params = {};
      let gecerli = true;
      for (const [a, g] of Object.entries(girdiler)) {
        const v = sayiOku(g.value);
        const tanim = ALANLAR[a];
        const tamam = Number.isFinite(v) && v > 0;
        g.classList.toggle('hatali', !tamam);
        if (!tamam) { gecerli = false; continue; }
        params[a] = tanim.m ? v / 1000 : v;
      }
      params.material = malzeme.value;
      if (gecerli) this.islem.yayGonder(p.id, params);
    }, 650);
    for (const a of yayAlanlari(p.role, prm)) {
      const t = ALANLAR[a];
      const deger = prm[a];
      const g = el('input', {
        type: 'text', inputmode: 'decimal', class: 'sayi-girdi', 'aria-label': t.ad, title: t.ipucu,
        value: deger == null ? '' : t.m ? sayi(deger * 1000, deger * 1000 < 10 ? 2 : 1) : sayi(deger, Number.isInteger(deger) ? 0 : 2),
      });
      g.addEventListener('change', () => gonder());
      g.addEventListener('keydown', (e) => { if (e.key === 'Enter') { g.blur(); } });
      g.addEventListener('blur', () => { if (this._bekleyenCizim) setTimeout(() => this.ozellikCiz(), 0); });
      girdiler[a] = g;
      form.append(el('label', { class: 'form-etiket', title: t.ipucu }, t.ad),
        el('div', { class: 'girdi-kutu' }, g, t.birim ? el('span', { class: 'birim' }, t.birim) : null));
    }
    const malzeme = el('select', { class: 'secim-girdi', 'aria-label': 'Malzeme', title: 'Yay malzemesi (elastisite ve kayma modülü buna göre seçilir)' },
      MALZEMELER.map((m) => el('option', { value: m.k, selected: m.k === (prm.material || 'yay_celigi') }, m.ad)));
    malzeme.addEventListener('change', () => gonder.hemen());
    form.append(el('label', { class: 'form-etiket' }, 'Malzeme'), el('div', { class: 'girdi-kutu' }, malzeme));
    kap.append(form);

    this.kYazi = el('span', { class: 'k-deger' });
    kap.append(el('div', { class: 'k-satiri', title: 'Yay sabiti: ölçülerden çekirdekte hesaplanır (salt okunur)' },
      el('span', {}, 'Yay sabiti k'), this.kYazi));
    this._kSabitiYaz(p);

    // anlık değerler
    const canli = el('div', { class: 'canli-izgara' });
    const ekle = (ad, anahtar, bicim, grafik, ipucu) => {
      const d = el('span', { class: 'canli-deger' }, '—');
      const b = grafik ? el('button', { class: 'ikon-dugme mini', title: `${ad} grafiğini göster`, 'aria-label': `${ad} grafiği`, html: ikon.grafik, onclick: () => this.islem.grafikGoster(grafik) }) : null;
      canli.append(el('div', { class: 'canli-hucre', title: ipucu }, el('span', { class: 'canli-ad' }, ad), d, b));
      this.canliAlan.push({ d, f: (y) => bicim(y) });
      return d;
    };
    const s = (a) => `yay:${p.id}:${a}`;
    if (p.role === 'coil_spring') {
      ekle('Boy', 'length', (y) => mm(y?.length), s('length'), 'Yayın uçları arası anlık boyu');
      ekle('Sıkışma', 'comp', (y) => (y?.length != null && prm.free_length ? mm(prm.free_length - y.length) : '—'), null, 'Serbest boydan fark (pozitif: basılmış)');
      ekle('İç çap', 'inner_d', (y) => mm(y?.inner_d), s('inner_d'), 'Sarımların anlık iç çapı');
      ekle('Dış çap', 'outer_d', (y) => mm(y?.outer_d), s('outer_d'), 'Sarımların anlık dış çapı');
    } else {
      ekle('Boy', 'length', (y) => mm(y?.length), s('length'), 'Uçlar arası anlık mesafe');
    }
    ekle('Kuvvet', 'force', (y) => akilli(y?.force, 'N'), s('force'), 'Yayın anlık kuvveti');
    kap.append(el('div', { class: 'alan-baslik ince' }, 'Anlık değerler', el('span', { class: 'soluk' }, ' · gösterilen kare')), canli);
    return kap;
  }

  _kSabitiYaz(p = durum.parcalar.get(durum.secili)) {
    if (!this.kYazi || !p?.spring) return;
    const k = p.spring.k;
    if (k == null) { this.kYazi.textContent = '—'; return; }
    // burulma (tel/mandal) yayında k N·m/rad; diğerlerinde N/m
    if (p.role === 'wire_spring') this.kYazi.textContent = `${akilli(k * 1000 * Math.PI / 180)} N·mm/°`;
    else this.kYazi.textContent = `${akilli(k / 1000)} N/mm`;
  }

  _canliGuncelle(zorla) {
    const simdi = performance.now();
    if (!zorla && simdi - this.sonCanli < 90) {
      if (!this._canliZaman) this._canliZaman = setTimeout(() => { this._canliZaman = null; this._canliGuncelle(true); }, 100);
      return;
    }
    this.sonCanli = simdi;
    const kare = durum.kare;
    if (this.canliAlan.length) {
      const y = kare?.s?.[durum.secili] || null;
      for (const a of this.canliAlan) {
        const t = a.f(y);
        if (a.d.textContent !== t) a.d.textContent = t;
      }
    }
    for (const r of this.surucuCanli || []) {
      const v = kare?.d?.[r.id];
      const t = v ? `${akilli(v.value)} ${v.unit || ''}`.trim() : '—';
      if (r.d.textContent !== t) r.d.textContent = t;
    }
    for (const r of this.olcuCanli || []) {
      const t = mm(r.o.deger);
      if (r.d.textContent !== t) r.d.textContent = t;
    }
  }

  // ------------------------------------------------------------ sürücüler
  suruculeriCiz() {
    const k = this.surucuKart;
    if (k.contains(document.activeElement) && document.activeElement.matches('input')) {
      this._surucuBekle = true;
      return;
    }
    this._surucuBekle = false;
    k.innerHTML = '';
    this.surucuCanli = [];
    const liste = durum.suruculer || [];
    k.append(el('div', { class: 'kart-baslik' }, el('h3', {}, 'Sürücüler'), el('span', { class: 'sayac' }, String(liste.length))));
    if (!liste.length) {
      k.append(el('div', { class: 'kart-not' }, durum.model
        ? 'Henüz motor ya da kuvvet yok. Görünümdeki araç çubuğundan “Motor ekle” ya da “Kuvvet ekle”yi seçip bir parçaya tıklayın.'
        : 'Model açıldığında motorlar ve kuvvetler burada listelenir.'));
      return;
    }
    for (const d of liste) k.append(this._surucuSatiri(d));
    this._canliGuncelle(true);
  }

  _surucuSatiri(d) {
    const parca = durum.parcalar.get(d.part);
    const motor = d.kind === 'motor';
    const birim = motor ? (d.mode === 'torque' ? 'N·m' : 'dev/dk') : 'N';
    const anahtar = el('input', { type: 'checkbox', class: 'anahtar-girdi', checked: d.enabled !== false, 'aria-label': 'Etkin' });
    anahtar.addEventListener('change', () => this.islem.surucuGuncelle(d.id, { enabled: anahtar.checked }));
    const deger = el('input', { type: 'text', inputmode: 'decimal', class: 'sayi-girdi', value: sayi(d.value, Math.abs(d.value) < 10 && !Number.isInteger(d.value) ? 2 : Number.isInteger(d.value) ? 0 : 1),
      'aria-label': 'Değer', title: motor ? (d.mode === 'torque' ? 'Motor torku (N·m)' : 'Motor hızı (devir/dakika); eksi değer ters yönde döndürür') : 'Kuvvet büyüklüğü (N)' });
    const gonder = geciktir(() => {
      const v = sayiOku(deger.value);
      const tamam = Number.isFinite(v);
      deger.classList.toggle('hatali', !tamam);
      if (tamam) this.islem.surucuGuncelle(d.id, { value: v });
    }, 300);
    deger.addEventListener('change', () => gonder());
    deger.addEventListener('keydown', (e) => { if (e.key === 'Enter') deger.blur(); });
    deger.addEventListener('blur', () => { if (this._surucuBekle) setTimeout(() => this.suruculeriCiz(), 0); });
    const canli = el('span', { class: 'canli-deger kucuk' }, '—');
    this.surucuCanli.push({ id: d.id, d: canli });
    const satir = el('div', { class: `surucu-satir${d.enabled === false ? ' kapali' : ''}${d.bekliyor ? ' bekliyor' : ''}` },
      el('div', { class: 'surucu-ust' },
        el('span', { class: `surucu-ikon ${motor ? 'motor' : 'kuvvet'}`, html: motor ? ikon.motor : ikon.kuvvet }),
        el('div', { class: 'surucu-ad-kutu' },
          el('div', { class: 'surucu-ad' }, d.label || (motor ? 'Motor' : 'Kuvvet')),
          el('div', { class: 'surucu-parca', title: 'Uygulandığı parça' }, parca?.name || d.part)),
        el('label', { class: 'anahtar-etiket', title: d.enabled === false ? 'Kapalı — açmak için tıklayın' : 'Açık — kapatmak için tıklayın' }, anahtar, el('span', { class: 'anahtar' })),
        el('button', { class: 'ikon-dugme kucuk tehlike', title: 'Sürücüyü sil', 'aria-label': 'Sil', html: ikon.sil, onclick: () => this.islem.surucuSil(d.id) })),
      el('div', { class: 'surucu-alt' },
        motor ? this._kipSecici(d) : el('span', { class: 'kip-yazi' }, 'Kuvvet'),
        el('div', { class: 'girdi-kutu' }, deger, el('span', { class: 'birim' }, birim)),
      ),
      el('div', { class: 'surucu-canli', title: motor ? (d.mode === 'torque' ? 'Anlık hız' : 'Hızı korumak için gereken anlık tork') : 'Anlık değer' },
        el('span', { class: 'soluk' }, 'Anlık'), canli,
        el('button', { class: 'ikon-dugme mini', title: 'Grafiğini göster', 'aria-label': 'Grafik', html: ikon.grafik, onclick: () => this.islem.grafikGoster(`surucu:${d.id}`) })));
    satir.addEventListener('pointerenter', () => this.islem.vurgula([d.part]));
    satir.addEventListener('pointerleave', () => this.islem.vurgula([]));
    return satir;
  }

  _kipSecici(d) {
    const kap = el('div', { class: 'segment', role: 'radiogroup', 'aria-label': 'Motor kipi' });
    for (const [k, ad, ipucu] of [['speed', 'Hız', 'Sabit hızla döndür (dev/dk)'], ['torque', 'Tork', 'Sabit torkla döndür (N·m)']]) {
      kap.append(el('button', {
        class: `segment-dugme${d.mode === k ? ' aktif' : ''}`, role: 'radio', 'aria-checked': d.mode === k ? 'true' : 'false', title: ipucu,
        onclick: () => {
          if (d.mode === k) return;
          const deger = k === 'torque' ? 0.05 : 30;
          this.islem.surucuGuncelle(d.id, { mode: k, value: deger });
        },
      }, ad));
    }
    return kap;
  }

  // ------------------------------------------------------------ ölçüler
  olculeriCiz() {
    const k = this.olcuKart;
    k.innerHTML = '';
    this.olcuCanli = [];
    const liste = this.olcum.liste;
    k.append(el('div', { class: 'kart-baslik' }, el('h3', {}, 'Ölçüler'), el('span', { class: 'sayac' }, String(liste.length))));
    if (!liste.length) {
      k.append(el('div', { class: 'kart-not' }, 'Araç çubuğundan “Ölç”ü seçip parçalar üzerinde iki noktaya tıklayın; mesafe hareket boyunca canlı izlenir.'));
      return;
    }
    for (const o of liste) {
      const d = el('span', { class: 'canli-deger' }, mm(o.deger));
      this.olcuCanli.push({ o, d });
      k.append(el('div', { class: 'olcu-satir', title: this.olcum.aciklama(o) },
        el('span', { class: 'olcu-no' }, o.ad.replace('Ölçü ', '')),
        el('div', { class: 'olcu-govde' }, el('div', { class: 'olcu-ad' }, o.ad), el('div', { class: 'olcu-alt' }, this.olcum.aciklama(o).split(': ')[1])),
        d,
        el('button', { class: 'ikon-dugme mini', title: 'Grafiğini göster', 'aria-label': 'Grafik', html: ikon.grafik, onclick: () => this.islem.grafikGoster(`olcu:${o.id}`) }),
        el('button', { class: 'ikon-dugme mini tehlike', title: 'Ölçüyü sil', 'aria-label': 'Sil', html: ikon.sil, onclick: () => this.olcum.sil(o.id) })));
    }
  }

  // ------------------------------------------------------------ uyarılar
  uyarilariCiz() {
    const k = this.uyariKart;
    const u = durum.model?.warnings || [];
    k.hidden = !u.length;
    k.innerHTML = '';
    if (!u.length) return;
    k.append(el('details', { open: u.length <= 3 },
      el('summary', { class: 'kart-baslik' }, el('span', { class: 'uyari-ikon', html: ikon.uyari }), el('h3', {}, 'Uyarılar'), el('span', { class: 'sayac' }, String(u.length))),
      el('ul', { class: 'uyari-listesi' }, u.map((x) => el('li', {}, x)))));
  }
}

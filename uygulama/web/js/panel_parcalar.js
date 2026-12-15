// Sol panel: parça listesi (rol seçici, öneri nedeni) ve ilişkiler (mafsallar, atlanan ilişkiler).
import { olay, durum, el, ROL, yayMi, renkCss, EKLEM_TURU, rolMenusuAc, menuKapat } from './ortak.js';
import { ikon } from './ikonlar.js';

export class PanelParcalar {
  constructor(kok, islemler) {
    this.kok = kok;
    this.islem = islemler; // { rolDegistir(id, rol), sec(id), vurgula(idler) }
    this.satirlar = new Map();
    this.bekleyen = new Set();
    this.filtre = '';
    this._kur();
    olay.on('model', () => { this.bekleyen.clear(); menuKapat(); this.ciz(); });
    olay.on('secim', () => this._durumlar(true));
    olay.on('uzerinde', () => this._durumlar(false));
  }

  _kur() {
    this.ozet = el('div', { class: 'panel-ozet' });
    this.arama = el('input', { type: 'search', class: 'arama-girdi', placeholder: 'Parça ara…', 'aria-label': 'Parça ara', title: 'Parça adına göre süz' });
    this.arama.addEventListener('input', () => { this.filtre = this.arama.value.trim().toLocaleLowerCase('tr'); this._suz(); });
    this.liste = el('ul', { class: 'parca-listesi', role: 'listbox', 'aria-label': 'Parçalar' });
    this.liste.addEventListener('pointerleave', () => this.islem.vurgula([]));
    this.bos = el('div', { class: 'panel-bos' }, 'Model açıldığında parçalar burada listelenir.');
    this.iliskiOzet = el('span', { class: 'soluk' });
    this.iliskiler = el('div', { class: 'iliski-icerik' });
    this.iliskiKutu = el('details', { class: 'iliskiler' },
      el('summary', { title: 'Montaj ilişkilerinden kurulan mafsallar ve kullanılamayan ilişkiler' },
        el('span', { class: 'ozet-ok', html: ikon.ok }), el('span', { class: 'baslik' }, 'İlişkiler'), this.iliskiOzet),
      this.iliskiler);
    this.kok.append(
      el('div', { class: 'panel-baslik dikey' }, el('h2', {}, 'Parçalar'), this.ozet),
      el('div', { class: 'arama-kutu' }, el('span', { class: 'arama-ikon', html: ikon.ara }), this.arama),
      el('div', { class: 'liste-kap' }, this.liste, this.bos),
      this.iliskiKutu,
    );
  }

  ciz() {
    const m = durum.model;
    this.liste.innerHTML = '';
    this.satirlar.clear();
    this.bos.hidden = !!m;
    if (!m) {
      this.ozet.textContent = '';
      this.iliskiler.innerHTML = '';
      this.iliskiOzet.textContent = '';
      this.iliskiKutu.hidden = true;
      return;
    }
    const parcalar = m.parts;
    const yay = parcalar.filter((p) => yayMi(p.role)).length;
    const sabit = parcalar.filter((p) => p.role === 'fixed').length;
    const yok = parcalar.filter((p) => p.role === 'ignore').length;
    const ozet = [`${parcalar.length} parça`];
    if (yay) ozet.push(`${yay} yay`);
    if (sabit) ozet.push(`${sabit} sabit`);
    if (yok) ozet.push(`${yok} yok sayılan`);
    this.ozet.textContent = ozet.join(' · ');
    for (const p of parcalar) this.liste.append(this._satir(p));
    this._suz();
    this._durumlar(false);
    this._iliskileriCiz(m);
  }

  _satir(p) {
    const rolCip = el('button', {
      class: `rol-cip rol-${p.role}`, title: `Rol: ${ROL[p.role]?.ad || p.role} — değiştirmek için tıklayın`,
      'aria-label': `${p.name} rolü: ${ROL[p.role]?.ad || p.role}`, 'aria-haspopup': 'menu',
    }, el('span', { class: 'rol-cip-yazi' }, ROL[p.role]?.kisa || p.role), el('span', { class: 'rol-cip-ok', html: ikon.asagi }));
    rolCip.addEventListener('click', (e) => {
      e.stopPropagation();
      rolMenusuAc(rolCip, p.role, p.auto_role, (rol) => {
        this.bekleyen.add(p.id);
        satir.classList.add('bekliyor');
        this.islem.rolDegistir(p.id, rol);
      });
    });
    const degisti = p.auto_role && p.auto_role !== p.role;
    const ipucu = degisti
      ? el('div', { class: 'satir-ipucu degisti', title: `Önerilen rol: ${ROL[p.auto_role]?.ad} — ${p.role_reason || ''}` },
        el('span', {}, `Öneri: ${ROL[p.auto_role]?.ad || p.auto_role}`),
        el('button', { class: 'geri-al', title: `Önerilen role dön (${ROL[p.auto_role]?.ad})`, onclick: (e) => { e.stopPropagation(); this.bekleyen.add(p.id); satir.classList.add('bekliyor'); this.islem.rolDegistir(p.id, p.auto_role); } }, 'geri al'))
      : el('div', { class: 'satir-ipucu', title: p.role_reason ? `Otomatik öneri nedeni: ${p.role_reason}` : '' }, p.role_reason || '');
    const adParca = String(p.name || p.id).split('/');
    const ad = adParca.pop();
    const yol = adParca.length ? el('span', { class: 'ad-yol' }, `${adParca.join(' / ')} / `) : null;
    const satir = el('li', {
      class: `parca-satir rol-${p.role}`, role: 'option', dataset: { id: p.id },
      title: `${p.name}${p.file ? `\n${p.file}` : ''}`,
    },
    el('span', { class: 'renk-nokta', style: { background: renkCss(p.color) } }),
    el('div', { class: 'satir-govde' }, el('div', { class: 'satir-ad' }, yol, ad), ipucu),
    rolCip,
    el('span', { class: 'satir-bekle', title: 'Model yeniden kuruluyor…' }));
    satir.addEventListener('pointerenter', () => this.islem.vurgula([p.id]));
    satir.addEventListener('click', () => this.islem.sec(p.id));
    this.satirlar.set(p.id, satir);
    return satir;
  }

  _suz() {
    const f = this.filtre;
    for (const [id, s] of this.satirlar) {
      const p = durum.parcalar.get(id);
      const ad = `${p?.name || ''} ${p?.file || ''}`.toLocaleLowerCase('tr');
      s.hidden = !!f && !ad.includes(f);
    }
  }

  _durumlar(kaydir) {
    for (const [id, s] of this.satirlar) {
      s.classList.toggle('secili', id === durum.secili);
      s.setAttribute('aria-selected', id === durum.secili ? 'true' : 'false');
      s.classList.toggle('uzerinde', id === durum.uzerinde);
    }
    if (kaydir && durum.secili) this.satirlar.get(durum.secili)?.scrollIntoView({ block: 'nearest' });
  }

  _iliskileriCiz(m) {
    const ad = (id) => (id == null ? 'Zemin' : durum.parcalar.get(id)?.name || id);
    const eklemler = m.joints || [];
    const atlanan = m.skipped_mates || [];
    this.iliskiKutu.hidden = !eklemler.length && !atlanan.length;
    const oz = [`${eklemler.length} mafsal`];
    if (atlanan.length) oz.push(`${atlanan.length} kullanılmadı`);
    this.iliskiOzet.textContent = oz.join(' · ');
    this.iliskiler.innerHTML = '';
    const liste = el('ul', { class: 'eklem-listesi' });
    for (const j of eklemler) {
      const tur = EKLEM_TURU[j.kind] || j.kind;
      const li = el('li', { class: 'eklem-satir', title: `${j.label}\n${ad(j.a)} ↔ ${ad(j.b)}\nİlişkiler: ${(j.mates || []).join(', ')}` },
        el('span', { class: `eklem-rozet eklem-${j.kind}` }, tur),
        el('div', { class: 'eklem-govde' },
          el('div', { class: 'eklem-ad' }, `${ad(j.a)} ↔ ${ad(j.b)}`),
          el('div', { class: 'eklem-alt' }, j.label || '')));
      li.addEventListener('pointerenter', () => this.islem.vurgula([j.a, j.b].filter(Boolean)));
      li.addEventListener('pointerleave', () => this.islem.vurgula([]));
      li.addEventListener('click', () => this.islem.sec(j.a));
      liste.append(li);
    }
    this.iliskiler.append(liste);
    if (atlanan.length) {
      this.iliskiler.append(el('div', { class: 'alt-baslik', title: 'Bu ilişkiler fiziğe aktarılmadı' }, 'Kullanılmayan ilişkiler'));
      const al = el('ul', { class: 'atlanan-listesi' });
      for (const a of atlanan) {
        al.append(el('li', { class: 'atlanan-satir', title: `${a.name} (${a.type})\n${a.reason}` },
          el('span', { class: 'atlanan-ikon', html: ikon.uyari }),
          el('div', {}, el('div', { class: 'eklem-ad' }, a.name), el('div', { class: 'eklem-alt' }, a.reason))));
      }
      this.iliskiler.append(al);
    }
  }

  bekliyorMu(id) { return this.bekleyen.has(id); }
}

// Ölçümler: iki malzeme noktası arasındaki canlı mesafe. Noktalar parça-yerel koordinatta
// saklanır ve her karede gövde pozlarından yeniden hesaplanır.
import * as THREE from 'three';
import { olay, durum, el, mm } from './ortak.js';
import { govdeOfset } from './sahne.js';

const RENK = new THREE.Color('#0f3fb3');

let noktaDokusu = null;
function nokta() {
  if (!noktaDokusu) {
    const c = document.createElement('canvas');
    c.width = c.height = 64;
    const g = c.getContext('2d');
    g.fillStyle = '#fff';
    g.beginPath(); g.arc(32, 32, 30, 0, Math.PI * 2); g.fill();
    g.fillStyle = '#000';
    g.beginPath(); g.arc(32, 32, 20, 0, Math.PI * 2); g.fill();
    noktaDokusu = new THREE.CanvasTexture(c);
  }
  return noktaDokusu;
}

/** Üstte çizilen çizgi + uç noktaları (ölçü ve sürükleme için ortak). */
export function isaretCizgisi(renk = RENK, boyut = 9) {
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(new Float32Array(6), 3));
  const cizgi = new THREE.Line(g, new THREE.LineBasicMaterial({ color: renk, depthTest: false, transparent: true, opacity: 0.95 }));
  const noktalar = new THREE.Points(g, new THREE.PointsMaterial({ color: renk, size: boyut, sizeAttenuation: false, map: nokta(), alphaTest: 0.3, depthTest: false, transparent: true }));
  cizgi.renderOrder = 30; noktalar.renderOrder = 31;
  cizgi.frustumCulled = false; noktalar.frustumCulled = false;
  cizgi.raycast = () => {}; noktalar.raycast = () => {};
  const grup = new THREE.Group();
  grup.add(cizgi, noktalar);
  return {
    grup,
    ayarla(a, b) {
      const p = g.attributes.position;
      p.setXYZ(0, a.x, a.y, a.z);
      p.setXYZ(1, (b || a).x, (b || a).y, (b || a).z);
      p.needsUpdate = true;
      g.setDrawRange(0, b ? 2 : 1);
    },
    dispose() { g.dispose(); cizgi.material.dispose(); noktalar.material.dispose(); },
  };
}

export class Olcum {
  constructor(sahne, katman) {
    this.sahne = sahne;
    this.katman = katman; // HTML etiket katmanı
    this.liste = [];
    this.sayac = 1;
    this.gecici = null;
    olay.on('sahne:oncesi', () => this._guncelle());
    olay.on('sahne:cizildi', () => this._etiketleriKonumla());
  }

  /** Dünya noktasını parça-yerel noktaya çevirir (gösterilen poza göre). */
  yerelNokta(parcaId, dunya) {
    const p = this.sahne.parcalar.get(parcaId);
    if (!p) return null;
    p.grup.updateMatrixWorld(true);
    return { parca: parcaId, yerel: p.grup.worldToLocal(dunya.clone()) };
  }

  dunyaNoktasi(u, hedef = new THREE.Vector3()) {
    const p = this.sahne.parcalar.get(u.parca);
    if (!p) return null;
    return hedef.copy(u.yerel).applyMatrix4(p.grup.matrixWorld);
  }

  /** Kaydedilmiş bir karede (grafik için) uç noktanın dünya konumu. */
  _kareNoktasi(u, kare, hedef) {
    const p = this.sahne.parcalar.get(u.parca);
    if (!p) return null;
    const o = govdeOfset(kare, u.parca);
    const q = this._q || (this._q = new THREE.Quaternion());
    hedef.copy(u.yerel);
    if (o >= 0) {
      const b = kare.b;
      q.set(b[o + 4], b[o + 5], b[o + 6], b[o + 3]).normalize();
      hedef.applyQuaternion(q);
      hedef.x += b[o]; hedef.y += b[o + 1]; hedef.z += b[o + 2];
    } else {
      hedef.applyQuaternion(p.q0).add(p.p0);
    }
    return hedef;
  }

  /** Verilen karede ölçünün değeri (m). */
  kareDegeri(o, kare) {
    const a = this._kareNoktasi(o.a, kare, this._a || (this._a = new THREE.Vector3()));
    const b = this._kareNoktasi(o.b, kare, this._b || (this._b = new THREE.Vector3()));
    return a && b ? a.distanceTo(b) : null;
  }

  ilkNokta(u) {
    this.geciciTemizle();
    const c = isaretCizgisi(RENK, 10);
    this.sahne.isaretGrup.add(c.grup);
    this.gecici = { a: u, cizgi: c, imlec: null };
    this._guncelle();
    this.sahne.ciz();
  }

  geciciImlec(dunya) {
    if (!this.gecici) return;
    this.gecici.imlec = dunya ? dunya.clone() : null;
    this.sahne.ciz();
  }

  geciciTemizle() {
    if (!this.gecici) return;
    this.sahne.isaretGrup.remove(this.gecici.cizgi.grup);
    this.gecici.cizgi.dispose();
    this.gecici = null;
    this.sahne.ciz();
  }

  ekle(a, b) {
    this.geciciTemizle();
    const c = isaretCizgisi(RENK, 9);
    this.sahne.isaretGrup.add(c.grup);
    const o = { id: `o${this.sayac}`, ad: `Ölçü ${this.sayac}`, a, b, cizgi: c, deger: null };
    this.sayac++;
    o.etiket = el('div', { class: 'olcu-etiket', title: this.aciklama(o) },
      el('span', { class: 'olcu-no' }, o.ad.replace('Ölçü ', '')), el('span', { class: 'olcu-deger' }, '—'));
    this.katman.append(o.etiket);
    this.liste.push(o);
    this._guncelle();
    this.sahne.ciz();
    olay.emit('olcumler', this.liste);
    return o;
  }

  aciklama(o) {
    const ad = (id) => durum.parcalar.get(id)?.name || id;
    return `${o.ad}: ${ad(o.a.parca)} ↔ ${ad(o.b.parca)}`;
  }

  sil(id) {
    const i = this.liste.findIndex((o) => o.id === id);
    if (i < 0) return;
    const [o] = this.liste.splice(i, 1);
    this.sahne.isaretGrup.remove(o.cizgi.grup);
    o.cizgi.dispose();
    o.etiket.remove();
    this.sahne.ciz();
    olay.emit('olcumler', this.liste);
  }

  hepsiniSil() {
    for (const o of [...this.liste]) this.sil(o.id);
    this.geciciTemizle();
    this.sayac = 1;
  }

  /** Parçası artık olmayan ölçüleri kaldırır. */
  ayikla() {
    for (const o of [...this.liste]) {
      if (!this.sahne.parcalar.has(o.a.parca) || !this.sahne.parcalar.has(o.b.parca)) this.sil(o.id);
    }
  }

  _guncelle() {
    const a = new THREE.Vector3(), b = new THREE.Vector3();
    for (const o of this.liste) {
      if (!this.dunyaNoktasi(o.a, a) || !this.dunyaNoktasi(o.b, b)) continue;
      o.cizgi.ayarla(a, b);
      o.deger = a.distanceTo(b);
      o.orta = a.clone().add(b).multiplyScalar(0.5);
    }
    if (this.gecici) {
      if (this.dunyaNoktasi(this.gecici.a, a)) this.gecici.cizgi.ayarla(a, this.gecici.imlec);
    }
  }

  _etiketleriKonumla() {
    for (const o of this.liste) {
      if (!o.orta) continue;
      const e = this.sahne.ekranKonumu(o.orta);
      o.etiket.style.transform = `translate(${e.x.toFixed(1)}px, ${e.y.toFixed(1)}px) translate(-50%, -50%)`;
      o.etiket.style.display = e.gorunur ? '' : 'none';
      const yazi = mm(o.deger, 2);
      const d = o.etiket.lastChild;
      if (d.textContent !== yazi) d.textContent = yazi;
    }
  }
}

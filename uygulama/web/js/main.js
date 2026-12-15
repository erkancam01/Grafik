// SW Analiz arayüzü — giriş noktası: modülleri bağlar, sunucu iletilerini işler.
import { olay, durum, el, $, toast, dosyaAdi, calisiyor, modelVar } from './ortak.js';
import { ikon } from './ikonlar.js';
import { Baglanti } from './baglanti.js';
import { Sahne } from './sahne.js';
import { Kayit, Zaman } from './zaman.js';
import { Olcum } from './olcum.js';
import { Araclar } from './araclar.js';
import { PanelParcalar } from './panel_parcalar.js';
import { PanelOzellik } from './panel_ozellik.js';
import { Grafik } from './grafik.js';

const gorunum = $('#gorunum');
const bag = new Baglanti();
const sahne = new Sahne(gorunum);
const kayit = new Kayit();
const olcum = new Olcum(sahne, $('#etiket-katmani'));
const zaman = new Zaman($('#dok'), bag, kayit, sahne);

let bekleyenSayac = 1;

function gonder(msg) {
  if (bag.gonder(msg)) return true;
  toast('Sunucuya bağlı değil; işlem gönderilemedi.', 'warn');
  return false;
}

// ---------------------------------------------------------------- ortak işlemler
const islem = {
  sec(id) {
    if (id && !durum.parcalar.has(id)) id = null;
    if (durum.secili === id) return;
    durum.secili = id;
    sahne.vurguGuncelle();
    olay.emit('secim', id);
  },
  vurgula(idler) { sahne.vurgula(idler); },
  rolDegistir(id, rol) { gonder({ t: 'set_role', part: id, role: rol }); },
  yayGonder(id, params) { gonder({ t: 'set_spring', part: id, params }); },
  surucuEkle(d) {
    if (!gonder({ t: 'add_driver', driver: d })) return;
    // sunucu yeni listeyi (model ya da drivers iletisiyle) yollayana kadar geçici satır
    durum.suruculer = [...durum.suruculer, { ...d, id: `bekleyen-${bekleyenSayac++}`, bekliyor: true }];
    suruculerDegisti();
  },
  surucuGuncelle(id, yama) {
    const d = durum.suruculer.find((x) => x.id === id);
    if (!d) return;
    const yeni = { ...d, ...yama };
    if (!d.bekliyor && !gonder({ t: 'update_driver', id, value: yeni.value, mode: yeni.mode, enabled: yeni.enabled !== false })) return;
    durum.suruculer = durum.suruculer.map((x) => (x.id === id ? yeni : x));
    suruculerDegisti();
  },
  surucuSil(id) {
    const d = durum.suruculer.find((x) => x.id === id);
    if (!d) return;
    if (!d.bekliyor && !gonder({ t: 'remove_driver', id })) return;
    durum.suruculer = durum.suruculer.filter((x) => x.id !== id);
    suruculerDegisti();
  },
  grafikGoster(k) { olay.emit('grafik:goster', k); },
  aracSec(k) { araclar.sec(k); },
};

function suruculerDegisti() {
  sahne.suruculeriCiz(durum.suruculer);
  olay.emit('suruculer', durum.suruculer);
}

const araclar = new Araclar(gorunum, sahne, bag, olcum, islem);
new PanelParcalar($('#sol'), islem);
new PanelOzellik($('#sag'), islem, olcum);
const grafik = new Grafik($('#grafik-cekmece'), kayit, zaman, olcum);

olay.on('uzerinde', () => sahne.vurguGuncelle());

// görünümün araç paleti ve grafik çekmecesiyle örtülen kenarları: bakış merkezi boş alana kayar
function bosluklar() {
  const p = document.querySelector('.arac-paleti');
  const sol = p && modelVar() ? p.offsetLeft + p.offsetWidth : 0;
  const c = $('#grafik-cekmece');
  sahne.kenarBosluk(sol, grafik.acik ? c.offsetHeight + 12 : 0);
}
olay.on('grafik:durum', bosluklar);
olay.on('model', bosluklar);
new ResizeObserver(bosluklar).observe(gorunum);
olay.on('canliya-don', () => zaman.canliyaDon());

// ---------------------------------------------------------------- üst çubuk
$('#logo').innerHTML = ikon.logo;
$('#btn-ac').innerHTML = `${ikon.ac}<span>Aç…</span>`;
$('#btn-ornek').innerHTML = `${ikon.ornek}<span>Örnek</span>`;
$('#btn-kisayol').innerHTML = ikon.klavye;
$('#bos-ac').innerHTML = `${ikon.ac}<span>Aç…</span>`;
$('#bos-ornek').innerHTML = `${ikon.ornek}<span>Örneği aç</span>`;
$('#birak-ikon').innerHTML = ikon.yukle;

const ac = () => gonder({ t: 'open_dialog' });
const ornek = () => gonder({ t: 'open_demo' });
$('#btn-ac').addEventListener('click', ac);
$('#bos-ac').addEventListener('click', ac);
$('#btn-ornek').addEventListener('click', ornek);
$('#bos-ornek').addEventListener('click', ornek);
$('#bos-tarayici').addEventListener('click', () => $('#dosya-secici').click());
$('#dosya-secici').addEventListener('change', (e) => {
  const f = e.target.files?.[0];
  if (f) yukle(f);
  e.target.value = '';
});
const kisayol = $('#kisayol-kutu');
$('#btn-kisayol').addEventListener('click', (e) => { e.stopPropagation(); kisayol.hidden = !kisayol.hidden; });
document.addEventListener('pointerdown', (e) => { if (!kisayol.hidden && !kisayol.contains(e.target)) kisayol.hidden = true; });

const DURUM_YAZI = {
  idle: 'Model yok', building: 'Kuruluyor', ready: 'Hazır', running: 'Çalışıyor', paused: 'Duraklatıldı', error: 'Hata',
};

function ustGuncelle() {
  const st = durum.sunucu.state;
  const hap = $('#durum-hap');
  hap.dataset.durum = durum.bagli ? st : 'kopuk';
  hap.querySelector('.durum-yazi').textContent = durum.bagli ? (DURUM_YAZI[st] || st) : 'Bağlantı yok';
  hap.title = durum.sunucu.message || 'Benzetim durumu';
  const m = durum.model;
  $('#dosya-ad').textContent = m ? m.name || 'Model' : 'Model açık değil';
  const dosya = dosyaAdi(durum.dosya);
  $('#dosya-yol').textContent = dosya && dosya !== m?.name ? dosya : '';
  $('#dosya-bilgi').title = durum.dosya || '';
  document.body.dataset.durum = st;
}

// ---------------------------------------------------------------- katmanlar
let yerelYukleme = null; // { ilerleme, mesaj }

function katmanlariGuncelle() {
  const st = durum.sunucu.state;
  $('#bos-durum').hidden = modelVar() || st === 'building' || !!yerelYukleme;
  const kurulum = st === 'building' || !!yerelYukleme;
  $('#kurulum').hidden = !kurulum;
  if (kurulum) {
    const ilerleme = yerelYukleme ? yerelYukleme.ilerleme : durum.sunucu.progress;
    const mesaj = yerelYukleme ? yerelYukleme.mesaj : durum.sunucu.message || 'Model kuruluyor…';
    $('#kurulum-mesaj').textContent = mesaj;
    const belirli = Number.isFinite(ilerleme) && ilerleme > 0;
    $('#kurulum-yuzde').textContent = belirli ? `%${Math.round(ilerleme * 100)}` : '';
    $('#kurulum-dolu').style.width = belirli ? `${Math.max(3, ilerleme * 100)}%` : '35%';
    $('#kurulum').classList.toggle('belirsiz', !belirli);
  }
}

// ---------------------------------------------------------------- sunucu iletileri
let herBaglandi = false;
olay.on('baglanti', ({ acik }) => {
  if (acik) herBaglandi = true;
  $('#baglanti-bandi').hidden = acik;
  $('#baglanti-yazi').textContent = herBaglandi ? 'Bağlantı koptu, yeniden bağlanılıyor…' : 'Sunucuya bağlanılıyor…';
  if (!acik && araclar.surukleme) araclar._surukleBitir();
  ustGuncelle();
});

olay.on('ws:hello', (m) => {
  durum.dosya = m.file || null;
  ustGuncelle();
});

let sonHata = '';
olay.on('ws:status', (m) => {
  const onceki = durum.sunucu.state;
  durum.sunucu = { state: m.state || 'idle', message: m.message || '', progress: Number(m.progress) || 0 };
  if (m.state === 'error' && m.message && m.message !== sonHata) toast(m.message, 'error');
  sonHata = m.state === 'error' ? m.message : '';
  if (m.state === 'idle' && modelVar() && onceki !== 'idle') modeliKapat();
  olay.emit('sunucu-durumu', durum.sunucu);
  ustGuncelle();
  katmanlariGuncelle();
  zaman.cizelgeGuncelle();
});

olay.on('ws:toast', (m) => toast(m.text || '', m.level || 'info'));

const anahtar = (m) => `${m.name}|${(m.parts || []).map((p) => `${p.id}:${p.mesh_url}`).join(',')}`;
let yuklenen = null; // sahnedeki modelin anahtarı
let yukleme = null;

function modelDurumunaAl(m) {
  durum.model = m;
  durum.parcalar = new Map((m.parts || []).map((p) => [p.id, p]));
  durum.eklemler = m.joints || [];
  durum.suruculer = m.drivers || [];
  durum.ayar = { ...durum.ayar, ...(m.settings || {}) };
  if (durum.secili && !durum.parcalar.has(durum.secili)) durum.secili = null;
}

function modelSonrasi(yeni) {
  sahne.modelGuncelle(durum.model);
  sahne.suruculeriCiz(durum.suruculer);
  sahne.vurguGuncelle();
  if (yeni) olcum.hepsiniSil(); else olcum.ayikla();
  olay.emit('model', { yeni });
  zaman.yenidenGoster();
  katmanlariGuncelle();
  ustGuncelle();
  document.body.dataset.model = 'hazir';
}

olay.on('ws:model', async (m) => {
  if (!Array.isArray(m.parts)) return;
  modelDurumunaAl(m);
  const a = anahtar(m);
  if (yuklenen === a) { modelSonrasi(false); return; }
  if (yukleme && yukleme.a === a) return; // süren yükleme bitince son iletiyi uygular
  const bu = (yukleme = { a });
  yuklenen = null;
  durum.secili = null;
  kayit.temizle();
  durum.canli = true;
  document.body.dataset.model = 'yukleniyor';
  yerelYukleme = { ilerleme: 0, mesaj: 'Parça ağları yükleniyor…' };
  katmanlariGuncelle();
  ustGuncelle();
  olay.emit('secim', null);
  const sonuc = await sahne.modelYukle(m, (i, mesaj) => { if (yukleme === bu) { yerelYukleme = { ilerleme: i, mesaj }; katmanlariGuncelle(); } });
  if (yukleme !== bu) return;
  yukleme = null;
  yerelYukleme = null;
  if (!sonuc) return;
  yuklenen = a;
  if (sonuc.hatali?.length) toast(`${sonuc.hatali.length} parçanın ağı yüklenemedi; bu parçalar görünmeyecek.`, 'warn');
  modelSonrasi(true);
});

// sözleşmede yok ama desteklenir: yalnızca sürücü listesi
olay.on('ws:drivers', (m) => {
  if (!Array.isArray(m.drivers)) return;
  durum.suruculer = m.drivers;
  if (durum.model) durum.model.drivers = m.drivers;
  suruculerDegisti();
});

olay.on('ws:frame', (m) => zaman.kareGeldi(m));

function modeliKapat() {
  durum.model = null;
  durum.parcalar = new Map();
  durum.eklemler = [];
  durum.suruculer = [];
  durum.secili = null;
  yuklenen = null;
  sahne.temizle();
  sahne.zemin.clear();
  olcum.hepsiniSil();
  kayit.temizle();
  zaman.yenidenGoster();
  document.body.dataset.model = 'yok';
  olay.emit('model', { yeni: true });
  olay.emit('secim', null);
  katmanlariGuncelle();
  ustGuncelle();
}

// ---------------------------------------------------------------- dosya bırakma / yükleme
async function yukle(dosya) {
  if (!/\.(swanaliz|zip)$/i.test(dosya.name)) {
    toast('Yalnızca .swanaliz dosyaları açılabilir.', 'warn');
    return;
  }
  const fd = new FormData();
  fd.append('file', dosya, dosya.name);
  toast(`“${dosya.name}” yükleniyor…`, 'info', 2200);
  try {
    const r = await fetch('/api/upload', { method: 'POST', body: fd });
    if (!r.ok) {
      let neden = '';
      try { neden = (await r.json()).error || ''; } catch { /* yoksay */ }
      toast(`“${dosya.name}” açılamadı${neden ? `: ${neden}` : ''}.`, 'error');
    }
  } catch {
    toast('Dosya yüklenemedi: sunucuya ulaşılamadı.', 'error');
  }
}

let surukleSayac = 0;
const birak = $('#birak-katmani');
const dosyaVar = (e) => [...(e.dataTransfer?.types || [])].includes('Files');
window.addEventListener('dragenter', (e) => { if (!dosyaVar(e)) return; e.preventDefault(); surukleSayac++; birak.hidden = false; });
window.addEventListener('dragover', (e) => { if (!dosyaVar(e)) return; e.preventDefault(); e.dataTransfer.dropEffect = 'copy'; });
window.addEventListener('dragleave', (e) => { if (!dosyaVar(e)) return; surukleSayac = Math.max(0, surukleSayac - 1); if (!surukleSayac) birak.hidden = true; });
window.addEventListener('drop', (e) => {
  if (!dosyaVar(e)) return;
  e.preventDefault();
  surukleSayac = 0;
  birak.hidden = true;
  const f = e.dataTransfer.files?.[0];
  if (f) yukle(f);
});

// ---------------------------------------------------------------- klavye
function yaziAlani(t) {
  if (!t || !t.closest) return false;
  const g = t.closest('input, select, textarea, [contenteditable]');
  if (!g) return false;
  return !(g.type === 'range' || g.type === 'checkbox');
}
document.addEventListener('keydown', (e) => {
  if (yaziAlani(e.target)) {
    if (e.key === 'Escape') e.target.blur();
    return;
  }
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  switch (e.key) {
    case ' ':
      e.preventDefault();
      if (!e.repeat) zaman.oynatDuraklat();
      break;
    case 'f': case 'F':
      sahne.sigdir(true);
      break;
    case 'Escape':
      if (!kisayol.hidden) kisayol.hidden = true;
      else if (araclar.surukleme) araclar._surukleBitir();
      else if (durum.arac !== 'sec') araclar.sec('sec');
      else islem.sec(null);
      break;
    case 'ArrowLeft': case 'ArrowRight':
      if (e.target?.type === 'range') return;
      if (!calisiyor() && kayit.kareler.length) {
        e.preventDefault();
        zaman.adimla((e.key === 'ArrowLeft' ? -1 : 1) * (e.shiftKey ? 10 : 1));
      }
      break;
    default:
  }
});
document.addEventListener('keyup', (e) => { if (e.key === ' ' && !yaziAlani(e.target)) e.preventDefault(); });

// ---------------------------------------------------------------- başlat
ustGuncelle();
katmanlariGuncelle();
olay.emit('model', { yeni: true });
bag.baglan();

// test ve hata ayıklama için
window.swAnaliz = {
  durum, sahne, kayit, olcum, zaman, araclar, grafik, islem,
  /** Parçanın görünür bir yüzey noktasının istemci (sayfa) koordinatı. */
  parcaNoktasi(id) {
    const c = sahne.parcaMerkezi(id);
    if (!c) return null;
    const r = gorunum.getBoundingClientRect();
    const e = sahne.ekranKonumu(c);
    for (let i = 0; i < 400; i++) {
      const a = i * 2.399963, rr = Math.sqrt(i) * 3;
      const x = r.left + e.x + Math.cos(a) * rr, y = r.top + e.y + Math.sin(a) * rr;
      const h = sahne.sec(x, y);
      if (h && h.id === id) return { x, y };
    }
    return null;
  },
};

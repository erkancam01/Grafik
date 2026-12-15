// SW Analiz arayüzü uçtan uca testi (Playwright + Chromium).
//
//   node testler/e2e/arayuz.test.mjs                      # ekran görüntüleri geçici klasöre
//   node testler/e2e/arayuz.test.mjs --dpr 2 --ekran docs/ekran
//
// Sahte sunucuyu (testler/sahte_sunucu.py) kendisi başlatır ve kapatır.
import { spawn } from 'node:child_process';
import { createRequire } from 'node:module';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright');

const KOK = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const arg = (ad, vars) => { const i = process.argv.indexOf(ad); return i > 0 ? process.argv[i + 1] : vars; };
const DPR = Number(arg('--dpr', '1'));
const EKRAN = path.resolve(KOK, arg('--ekran', path.join(os.tmpdir(), 'swanaliz-e2e')));
const SON_EKRAN = process.argv.includes('--ekran'); // docs/ekran'a yalnız seçilmiş görüntüler
const Z = DPR > 1 ? 4 : 1; // yazılımsal WebGL'de (SwiftShader) yüksek DPR çok yavaştır: süreleri uzat
const PYTHON = process.env.SWANALIZ_PYTHON
  || (fs.existsSync('/opt/mf/envs/chrono/bin/python') ? '/opt/mf/envs/chrono/bin/python' : 'python3');
fs.mkdirSync(EKRAN, { recursive: true });

let basarili = 0;
const hatalar = [];
function dogrula(kosul, mesaj) {
  if (kosul) { basarili++; console.log(`  ✓ ${mesaj}`); } else { hatalar.push(mesaj); console.log(`  ✗ ${mesaj}`); }
}
const bekle = (ms) => new Promise((r) => setTimeout(r, ms));

function bosPort() {
  return new Promise((res, rej) => {
    const s = net.createServer();
    s.listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => res(p)); });
    s.on('error', rej);
  });
}

function sunucuBaslat(port) {
  const p = spawn(PYTHON, [path.join(KOK, 'testler', 'sahte_sunucu.py'), '--port', String(port)], { stdio: ['ignore', 'pipe', 'pipe'] });
  let cikti = '';
  p.stdout.on('data', (d) => { cikti += d; });
  p.stderr.on('data', (d) => { cikti += d; });
  p.cikti = () => cikti;
  return p;
}

async function sunucuHazir(port, sure = 20000) {
  const t0 = Date.now();
  while (Date.now() - t0 < sure) {
    try {
      const r = await fetch(`http://127.0.0.1:${port}/`);
      if (r.ok) return true;
    } catch { /* henüz değil */ }
    await bekle(150);
  }
  return false;
}

async function main() {
  const port = Number(arg('--port', 0)) || await bosPort();
  let sunucu = sunucuBaslat(port);
  if (!await sunucuHazir(port)) throw new Error(`sahte sunucu başlamadı:\n${sunucu.cikti()}`);
  const url = `http://127.0.0.1:${port}/`;
  console.log(`Sahte sunucu: ${url}  ·  ekran görüntüleri: ${EKRAN} (dpr ${DPR})`);

  const tarayici = await chromium.launch({ args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
  const baglam = await tarayici.newContext({ viewport: { width: 1400, height: 900 }, deviceScaleFactor: DPR });
  const sayfa = await baglam.newPage();
  sayfa.setDefaultTimeout(30000 * Z);
  const konsolHatalari = [];
  // yeniden bağlanma adımında tarayıcının yazdığı bağlantı hatası beklenen bir durumdur
  sayfa.on('console', (m) => { if (m.type() === 'error' && !/WebSocket connection to .* failed/.test(m.text())) konsolHatalari.push(m.text()); });
  sayfa.on('pageerror', (e) => konsolHatalari.push(`pageerror: ${e.message}`));
  const giden = [];
  sayfa.on('websocket', (ws) => ws.on('framesent', (f) => { try { giden.push(JSON.parse(f.payload)); } catch { /* */ } }));

  const ekran = async (ad, secilmis = true) => {
    if (SON_EKRAN && !secilmis) return;
    await bekle(250);
    await sayfa.screenshot({ path: path.join(EKRAN, `${ad}.png`) });
  };
  const sw = (fn, a) => sayfa.evaluate(fn, a);
  const gonderildi = (t, kosul = () => true) => giden.some((m) => m.t === t && kosul(m));
  const hazirBekle = () => sayfa.waitForFunction(() => document.body.dataset.model === 'hazir'
    && ['ready', 'paused', 'running'].includes(document.body.dataset.durum)
    && document.getElementById('kurulum').hidden, null, { timeout: 30000 * Z });

  try {
    // 1 — boş durum
    console.log('1. Boş durum');
    await sayfa.goto(url);
    await sayfa.waitForSelector('#bos-durum:not([hidden])');
    await sayfa.waitForFunction(() => window.swAnaliz?.durum.bagli);
    dogrula((await sayfa.textContent('#bos-durum')).includes("SW Analiz'e Gönder"), 'karşılama kartı Türkçe yönergeyi gösteriyor');
    dogrula(await sayfa.isDisabled('.oynat-dugme'), 'model yokken Oynat pasif');
    await ekran(SON_EKRAN ? 'arayuz-1-bos' : '01-bos');

    // 2 — örnek model
    console.log('2. Örnek model');
    await sayfa.click('#bos-ornek');
    await sayfa.waitForSelector('#kurulum:not([hidden])', { timeout: 5000 * Z });
    dogrula((await sayfa.textContent('#kurulum-mesaj')).length > 3, `kurulum katmanı mesajı: “${await sayfa.textContent('#kurulum-mesaj')}”`);
    await ekran(SON_EKRAN ? 'arayuz-8-kurulum' : '01b-kurulum');
    await hazirBekle();
    dogrula(gonderildi('open_demo'), 'open_demo gönderildi');
    const satir = await sayfa.locator('.parca-satir').count();
    dogrula(satir === 13, `parça listesi 13 satır (${satir})`);
    dogrula((await sayfa.textContent('.panel-ozet')).includes('13 parça'), 'özet sayıları gösteriliyor');
    dogrula(await sayfa.isHidden('#bos-durum'), 'boş durum gizlendi');
    const mesh = await sw(() => [...window.swAnaliz.sahne.parcalar.values()].filter((p) => p.mesh.geometry.attributes.position?.count > 0).length);
    dogrula(mesh === 13, `13 parçanın ağı yüklendi (${mesh})`);
    await sayfa.hover('.parca-satir[data-id="c6"]');
    dogrula(await sw(() => window.swAnaliz.sahne.vurgular.has('c6') && window.swAnaliz.sahne.konturVar), 'satır üzerine gelince parça 3B’de vurgulanıyor');
    await sayfa.click('.iliskiler summary');
    dogrula((await sayfa.locator('.eklem-satir').count()) === 7 && (await sayfa.locator('.atlanan-satir').count()) === 3, 'ilişkiler: 7 mafsal, 3 kullanılmayan ilişki');
    await ekran('02-model', false);
    await sayfa.click('.iliskiler summary');

    // 3 — yay seçimi + oynat
    console.log('3. Yay seçimi ve oynatma');
    await sayfa.click('.parca-satir[data-id="c8"]');
    await sayfa.waitForSelector('.yay-bolumu');
    dogrula((await sayfa.textContent('.k-deger')).includes('N/mm'), 'yay sabiti N/mm olarak gösteriliyor');
    dogrula((await sayfa.locator('.yay-bolumu .sayi-girdi').count()) === 4, 'helezon yay için 4 ölçü alanı');
    await sayfa.click('.oynat-dugme');
    await sayfa.waitForFunction(() => window.swAnaliz.kayit.kareler.length > 45, null, { timeout: 20000 * Z });
    dogrula(gonderildi('play'), 'play gönderildi');
    dogrula((await sayfa.textContent('.zaman-deger')) !== '0,000 s', 'benzetim zamanı ilerliyor');
    dogrula((await sayfa.textContent('.zaman-alt')).includes('gerçek zaman'), 'gerçek zaman oranı gösteriliyor');
    const canli = await sayfa.locator('.canli-izgara .canli-deger').allTextContents();
    dogrula(canli.every((t) => t !== '—'), `yay anlık değerleri dolu (${canli.join(' | ')})`);
    const boru = await sw(() => { const p = window.swAnaliz.sahne.parcalar.get('c8'); return !!p.boru?.mesh.visible && !p.mesh.visible; });
    dogrula(boru, 'yay borusu çiziliyor, rijit ağ gizli');
    await ekran(SON_EKRAN ? 'arayuz-2-yay-secili' : '03-yay-secili');

    // 4 — grafik
    console.log('4. Grafik çekmecesi');
    await sayfa.click('.canli-hucre:has-text("Kuvvet") .ikon-dugme');
    await sayfa.waitForSelector('#grafik-cekmece:not([hidden])');
    await bekle(800);
    dogrula(await sw(() => window.swAnaliz.grafik.seri === 'yay:c8:force'), 'grafikte yay kuvveti seçili');
    dogrula(await sw(() => !!window.swAnaliz.grafik.cizim), 'grafik çizildi');
    const kutu = await sayfa.locator('.grafik-tuval').boundingBox();
    await sayfa.mouse.move(kutu.x + kutu.width * 0.6, kutu.y + kutu.height * 0.5);
    await bekle(300);
    dogrula(await sayfa.isVisible('.grafik-ipucu'), 'grafik üzerinde okuma (hover) görünüyor');
    await ekran(SON_EKRAN ? 'arayuz-3-grafik' : '04-grafik');

    // 5 — yay ölçüsü değiştir (set_spring)
    console.log('5. Yay ölçüsü düzenleme');
    const tel = sayfa.locator('.yay-bolumu .sayi-girdi').first();
    await tel.fill('1,4');
    await tel.press('Enter');
    await sayfa.waitForFunction(() => Math.abs((window.swAnaliz.durum.parcalar.get('c8')?.spring?.wire_d || 0) - 0.0014) < 1e-9, null, { timeout: 15000 * Z });
    dogrula(gonderildi('set_spring', (m) => m.part === 'c8' && Math.abs(m.params.wire_d - 0.0014) < 1e-9 && m.params.material === 'yay_celigi'), 'set_spring metre cinsinden gönderildi');
    await hazirBekle();
    dogrula((await sayfa.locator('.yay-bolumu .sayi-girdi').first().inputValue()) === '1,40', 'yeni tel çapı modelden geri okundu');

    // 6 — elle çek
    console.log('6. Elle çek');
    await sayfa.click('.arac[data-arac="elle"]');
    dogrula(await sayfa.isVisible('.arac-yardim'), 'araç yardım şeridi görünüyor');
    const nokta = await sw(() => window.swAnaliz.parcaNoktasi('c7'));
    dogrula(!!nokta, 'sürgü üzerinde tutulacak nokta bulundu');
    const x0 = await sw(() => window.swAnaliz.sahne.parcalar.get('c7').grup.position.x);
    await sayfa.mouse.move(nokta.x, nokta.y);
    await sayfa.mouse.down();
    for (let i = 1; i <= 12; i++) { await sayfa.mouse.move(nokta.x - i * 9, nokta.y + i * 2); await bekle(60); }
    await bekle(900 * Z);
    dogrula(gonderildi('drag_start', (m) => m.part === 'c7' && m.point.length === 3), 'drag_start dünya noktasıyla gönderildi');
    dogrula(gonderildi('drag_move', (m) => Array.isArray(m.target)), 'drag_move hedefle gönderildi');
    dogrula(await sw(() => !!window.swAnaliz.araclar.surukleme), 'sürükleme çizgisi etkin');
    const x1 = await sw(() => window.swAnaliz.sahne.parcalar.get('c7').grup.position.x);
    dogrula(Math.abs(x1 - x0) > 0.002, `sürgü fareyi izledi (Δx = ${((x1 - x0) * 1000).toFixed(1)} mm)`);
    await ekran(SON_EKRAN ? 'arayuz-4-elle-cek' : '05-elle-cek');
    await sayfa.mouse.up();
    await bekle(200);
    dogrula(gonderildi('drag_end'), 'drag_end gönderildi');

    // 7 — ölç
    console.log('7. Ölçüm');
    await sayfa.click('.arac[data-arac="olc"]');
    const a = await sw(() => window.swAnaliz.parcaNoktasi('c7'));
    await sayfa.mouse.click(a.x, a.y);
    const b = await sw(() => window.swAnaliz.parcaNoktasi('c3'));
    await sayfa.mouse.click(b.x, b.y);
    await bekle(500);
    dogrula((await sw(() => window.swAnaliz.olcum.liste.length)) === 1, 'bir ölçü eklendi');
    const olcuYazi = await sayfa.textContent('.olcu-etiket .olcu-deger');
    dogrula(/\d+,\d\d mm/.test(olcuYazi), `ölçü etiketi mm gösteriyor (${olcuYazi})`);

    // 8 — motor ve kuvvet ekle
    console.log('8. Motor ve kuvvet');
    await sayfa.click('.arac[data-arac="motor"]');
    const d2 = await sw(() => window.swAnaliz.parcaNoktasi('c5'));
    await sayfa.mouse.click(d2.x, d2.y);
    await sayfa.waitForFunction(() => window.swAnaliz.durum.suruculer.length === 2 && !window.swAnaliz.durum.suruculer.some((d) => d.bekliyor), null, { timeout: 10000 * Z });
    dogrula(gonderildi('add_driver', (m) => m.driver.kind === 'motor' && m.driver.part === 'c5' && m.driver.joint === 'j2' && m.driver.mode === 'speed' && m.driver.value === 30), 'motor mafsal ekseniyle (j2) eklendi');
    await sayfa.click('.arac[data-arac="kuvvet"]');
    const by = await sw(() => window.swAnaliz.parcaNoktasi('c6'));
    await sayfa.mouse.click(by.x, by.y);
    await sayfa.waitForFunction(() => window.swAnaliz.durum.suruculer.length === 3 && !window.swAnaliz.durum.suruculer.some((d) => d.bekliyor), null, { timeout: 10000 * Z });
    dogrula(gonderildi('add_driver', (m) => m.driver.kind === 'force' && m.driver.value === 5 && m.driver.mode === 'force'), 'kuvvet 5 N ile eklendi');
    dogrula((await sayfa.locator('.surucu-satir').count()) === 3, 'sürücü listesinde 3 satır');
    // tork kipine geç
    await sayfa.locator('.surucu-satir').nth(1).locator('.segment-dugme:has-text("Tork")').click();
    await sayfa.waitForFunction(() => window.swAnaliz.durum.suruculer[1]?.mode === 'torque');
    dogrula(gonderildi('update_driver', (m) => m.mode === 'torque'), 'update_driver kip değişikliği gönderildi');
    await sayfa.locator('.surucu-satir').nth(1).locator('.anahtar-etiket').click();
    await sayfa.waitForFunction(() => window.swAnaliz.durum.suruculer[1]?.enabled === false);
    dogrula(gonderildi('update_driver', (m) => m.enabled === false), 'sürücü kapatıldı');
    const deger = sayfa.locator('.surucu-satir').nth(0).locator('.sayi-girdi');
    await deger.fill('45');
    await deger.press('Enter');
    await sayfa.waitForFunction(() => window.swAnaliz.durum.suruculer[0]?.value === 45);
    dogrula(gonderildi('update_driver', (m) => m.value === 45 && m.mode === 'speed' && m.enabled === true), 'motor hızı 45 dev/dk yapıldı');
    await sayfa.locator('.surucu-satir').nth(1).locator('.ikon-dugme.tehlike').click();
    await sayfa.waitForFunction(() => window.swAnaliz.durum.suruculer.length === 2);
    dogrula(gonderildi('remove_driver'), 'remove_driver gönderildi');
    dogrula(await sw(() => window.swAnaliz.sahne.surucuGorsel.size === 2), '3B görünümde 2 sürücü simgesi (motor + kuvvet oku)');

    // 9 — duraklat + zaman çizelgesinde gezin
    console.log('9. Zaman çizelgesi');
    await sayfa.click('.arac[data-arac="sec"]');
    await sayfa.click('.parca-satir[data-id="c8"]');
    if (!await sw(() => window.swAnaliz.durum.sunucu.state === 'running')) await sayfa.click('.oynat-dugme');
    await bekle(2500);
    await sayfa.click('.oynat-dugme'); // duraklat
    await sayfa.waitForFunction(() => window.swAnaliz.durum.sunucu.state === 'paused');
    const n = await sw(() => window.swAnaliz.kayit.kareler.length);
    const sonZaman = await sayfa.textContent('.zaman-deger');
    const kay = await sayfa.locator('.cizelge-kaydirici').boundingBox();
    await sayfa.mouse.click(kay.x + kay.width * 0.4, kay.y + kay.height / 2);
    await bekle(400);
    dogrula(await sw(() => !window.swAnaliz.durum.canli), 'kayıttan gösterim kipine geçildi');
    dogrula((await sayfa.textContent('.zaman-deger')) !== sonZaman, `gösterilen zaman değişti (${sonZaman} → ${await sayfa.textContent('.zaman-deger')})`);
    dogrula((await sayfa.textContent('.zaman-alt')).includes('kayıttan'), '“kayıttan gösteriliyor” notu');
    await sayfa.keyboard.press('ArrowRight');
    await sayfa.keyboard.press('ArrowRight');
    dogrula(await sw((n0) => window.swAnaliz.zaman.gosterilen < n0, n), 'ok tuşlarıyla kare kare ilerleniyor');
    await ekran(SON_EKRAN ? 'arayuz-5-zaman-kaydirma' : '06-zaman-kaydirma');
    await sayfa.click('.canli-dugme');
    dogrula(await sw(() => window.swAnaliz.durum.canli), 'canlıya dönüldü');

    // 10 — rol menüsü
    console.log('10. Rol değiştirme');
    await sayfa.click('.parca-satir[data-id="c11"] .rol-cip');
    await sayfa.waitForSelector('.rol-menu');
    await ekran('07-rol-menusu', false);
    await sayfa.click('.rol-menu-oge:has-text("Sabit")');
    await sayfa.waitForFunction(() => window.swAnaliz.durum.parcalar.get('c11')?.role === 'fixed', null, { timeout: 10000 * Z });
    dogrula(gonderildi('set_role', (m) => m.part === 'c11' && m.role === 'fixed'), 'set_role gönderildi');
    await hazirBekle();
    dogrula((await sayfa.textContent('.parca-satir[data-id="c11"] .rol-cip')).includes('Sabit'), 'liste yeni rolü gösteriyor');
    dogrula((await sayfa.textContent('.parca-satir[data-id="c11"] .satir-ipucu')).includes('Öneri'), 'öneriden farklı rol için “geri al” ipucu');

    // 11 — klavye
    console.log('11. Klavye');
    await sayfa.click('.parca-satir[data-id="c4"]');
    await sayfa.locator('#gorunum').hover({ position: { x: 400, y: 300 } });
    await sayfa.keyboard.press('Escape');
    dogrula(await sw(() => window.swAnaliz.durum.secili === null), 'Esc seçimi bıraktı');
    await sayfa.keyboard.press('Space');
    await sayfa.waitForFunction(() => window.swAnaliz.durum.sunucu.state === 'running');
    dogrula(true, 'Boşluk oynattı');
    await sayfa.keyboard.press('Space');
    await sayfa.waitForFunction(() => window.swAnaliz.durum.sunucu.state === 'paused');
    dogrula(true, 'Boşluk duraklattı');
    await sayfa.keyboard.press('f');

    // 11b — sıfırla, adım, hassasiyet, yerçekimi
    console.log('11b. Sıfırla, adım, hassasiyet, yerçekimi');
    await sayfa.click('#dok .ikon-dugme[aria-label="Sıfırla"]');
    const sifir = await sayfa.waitForFunction(() => window.swAnaliz.kayit.kareler.length === 1 && window.swAnaliz.kayit.son.t === 0
      && document.querySelector('.zaman-deger').textContent === '0,000 s', null, { timeout: 5000 * Z }).then(() => true, () => false);
    dogrula(sifir, 'Sıfırla t = 0’a döndü ve kayıt temizlendi');
    await sayfa.click('#dok .ikon-dugme[aria-label="Adım"]');
    await sayfa.waitForFunction(() => window.swAnaliz.kayit.son?.t > 0);
    dogrula(gonderildi('step'), 'Adım bir kare ilerletti');
    await sayfa.evaluate(() => { const h = document.querySelector('.hassasiyet-kaydirici'); h.value = '80'; h.dispatchEvent(new Event('input')); h.dispatchEvent(new Event('change')); });
    await sayfa.waitForFunction(() => window.swAnaliz.durum.model?.settings?.precision === 80, null, { timeout: 10000 * Z });
    dogrula(gonderildi('precision', (m) => m.value === 80), 'hassasiyet 80 gönderildi, model yeniden kuruldu');
    await hazirBekle();
    await sayfa.click('.dok-anahtar');
    dogrula(gonderildi('gravity', (m) => m.on === false), 'yerçekimi kapatıldı');
    await sayfa.click('.dok-anahtar');

    // 12 — yay borusu başarımı (5 yay × 300 nokta)
    console.log('12. Yay borusu başarımı');
    const ms = await sw(async () => {
      const { Boru } = await import('/js/sahne.js');
      const THREE = await import('three');
      const borular = Array.from({ length: 5 }, () => new Boru(new THREE.MeshStandardMaterial()));
      const p = new Float32Array(300 * 3);
      const t0 = performance.now();
      for (let k = 0; k < 60; k++) {
        for (let i = 0; i < 300; i++) { const a = i * 0.21; p[i * 3] = Math.cos(a) * 0.005; p[i * 3 + 1] = i * 1e-4 * (1 + 0.1 * Math.sin(k)); p[i * 3 + 2] = Math.sin(a) * 0.005; }
        for (const b of borular) b.guncelle(p, 0.0005);
      }
      return (performance.now() - t0) / 60;
    });
    dogrula(ms < 8, `5 yay × 300 nokta yeniden kurulumu kare başına ${ms.toFixed(2)} ms`);

    // 13 — 1280×720
    console.log('13. 1280×720');
    await sayfa.setViewportSize({ width: 1280, height: 720 });
    await sayfa.click('.parca-satir[data-id="c8"]');
    // ekran görüntüsü için: bildirimleri kapat, grafikte veri birikmesi için kısa süre oynat
    await sw(() => document.querySelectorAll('#toastlar .toast-kapat').forEach((b) => b.click()));
    if (!await sw(() => window.swAnaliz.durum.sunucu.state === 'running')) await sayfa.click('.oynat-dugme');
    await sayfa.waitForFunction(() => window.swAnaliz.kayit.kareler.length > 45, null, { timeout: 15000 * Z });
    await sayfa.click('.oynat-dugme'); // duraklat
    await bekle(600);
    const tasan = await sw(() => [...document.querySelectorAll('#dok .dok-grup, #ust .dugme, .arac-paleti')].filter((e) => {
      const r = e.getBoundingClientRect();
      return r.right > window.innerWidth + 0.5 || r.bottom > window.innerHeight + 0.5;
    }).length);
    dogrula(tasan === 0, '1280×720 pencerede taşan öğe yok');
    await ekran(SON_EKRAN ? 'arayuz-6-1280x720' : '08-1280x720');

    // 14 — bağlantı kopması ve yeniden bağlanma
    console.log('14. Yeniden bağlanma');
    sunucu.kill('SIGKILL'); // çökme benzetimi
    await sayfa.waitForSelector('#baglanti-bandi:not([hidden])', { timeout: 10000 * Z });
    dogrula((await sayfa.textContent('#baglanti-bandi')).includes('yeniden bağlanılıyor'), 'bağlantı koptu bandı görünüyor');
    await ekran('09-baglanti-koptu', false);
    sunucu = sunucuBaslat(port);
    await sunucuHazir(port);
    await sayfa.waitForSelector('#baglanti-bandi[hidden]', { state: 'attached', timeout: 15000 * Z });
    dogrula(true, 'yeniden bağlandı, bant kalktı');
    await sayfa.waitForSelector('#bos-durum:not([hidden])', { timeout: 10000 * Z });
    dogrula(true, 'modelsiz yeni sunucuda boş duruma dönüldü');

    // 15 — dosya bırakma (yükleme)
    console.log('15. Dosya yükleme');
    await sayfa.setViewportSize({ width: 1400, height: 900 });
    await sayfa.evaluate(async () => {
      // çok küçük ama geçerli bir zip (yalnız model.json) üret: saklama (store) yöntemi
      const ad = new TextEncoder().encode('model.json');
      const veri = new TextEncoder().encode(JSON.stringify({ format: 'swanaliz', version: 1, source: { assembly: 'Test.SLDASM' }, parts: [], mates: [] }));
      const crcTab = Array.from({ length: 256 }, (_, n) => { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; return c >>> 0; });
      let crc = 0xffffffff; for (const b of veri) crc = crcTab[(crc ^ b) & 0xff] ^ (crc >>> 8); crc = (crc ^ 0xffffffff) >>> 0;
      const yerel = new DataView(new ArrayBuffer(30)); yerel.setUint32(0, 0x04034b50, true); yerel.setUint16(4, 20, true); yerel.setUint32(14, crc, true); yerel.setUint32(18, veri.length, true); yerel.setUint32(22, veri.length, true); yerel.setUint16(26, ad.length, true);
      const merkez = new DataView(new ArrayBuffer(46)); merkez.setUint32(0, 0x02014b50, true); merkez.setUint16(4, 20, true); merkez.setUint16(6, 20, true); merkez.setUint32(16, crc, true); merkez.setUint32(20, veri.length, true); merkez.setUint32(24, veri.length, true); merkez.setUint16(28, ad.length, true);
      const merkezBas = 30 + ad.length + veri.length;
      const son = new DataView(new ArrayBuffer(22)); son.setUint32(0, 0x06054b50, true); son.setUint16(8, 1, true); son.setUint16(10, 1, true); son.setUint32(12, 46 + ad.length, true); son.setUint32(16, merkezBas, true);
      const dosya = new File([yerel, ad, veri, merkez, ad, son], 'Test.swanaliz', { type: 'application/zip' });
      const dt = new DataTransfer(); dt.items.add(dosya);
      for (const tur of ['dragenter', 'dragover', 'drop']) window.dispatchEvent(new DragEvent(tur, { dataTransfer: dt, bubbles: true, cancelable: true }));
    });
    await hazirBekle();
    dogrula((await sayfa.textContent('#dosya-ad')) === 'Test', 'bırakılan dosya yüklendi ve model adı üst çubukta');
    await ekran(SON_EKRAN ? 'arayuz-7-yuklendi' : '10-yuklendi', !SON_EKRAN);

    dogrula(konsolHatalari.length === 0, `konsolda hata yok${konsolHatalari.length ? `: ${konsolHatalari.join(' | ')}` : ''}`);
  } finally {
    await tarayici.close();
    sunucu.kill('SIGTERM');
  }

  console.log(`\n${basarili} doğrulama geçti, ${hatalar.length} başarısız.`);
  if (hatalar.length) {
    console.log(hatalar.map((h) => ` - ${h}`).join('\n'));
    process.exit(1);
  }
}

main().catch((e) => { console.error(e); process.exit(1); });

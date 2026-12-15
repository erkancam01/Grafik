// Gerçek sunucu (Chrono fiziği) + arayüz uçtan uca deneme.
// Kullanım: önce sunucuyu başlatın, sonra:
//   PYTHONPATH=uygulama python -m swanaliz --ornek --sunucu --port 8771
//   node testler/e2e/gercek_sunucu.test.mjs --port 8771 [--ekran klasor] [--dpr 1]
import { createRequire } from 'node:module';
import fs from 'node:fs';
import path from 'node:path';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright');

const arg = (ad, vars) => { const i = process.argv.indexOf(ad); return i > 0 ? process.argv[i + 1] : vars; };
const PORT = Number(arg('--port', 8771));
const EKRAN = arg('--ekran', null);
const DPR = Number(arg('--dpr', 1));
const bekle = (ms) => new Promise((r) => setTimeout(r, ms));

let hata = 0;
const dogrula = (k, ad) => { console.log(`${k ? '  ✓' : '  ✗'} ${ad}`); if (!k) hata++; };

const tarayici = await chromium.launch({ args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
const sayfa = await (await tarayici.newContext({ viewport: { width: 1400, height: 900 }, deviceScaleFactor: DPR })).newPage();
sayfa.setDefaultTimeout(120000);
const konsol = [];
sayfa.on('console', (m) => { if (m.type() === 'error') konsol.push(m.text()); });
sayfa.on('pageerror', (e) => konsol.push(`pageerror: ${e.message}`));
const gelen = [];
sayfa.on('websocket', (ws) => ws.on('framereceived', (f) => {
  try { const m = JSON.parse(f.payload); if (m.t !== 'frame') gelen.push(m); } catch { /* */ }
}));
const sw = (fn, a) => sayfa.evaluate(fn, a);
const ekran = async (ad) => { if (EKRAN) { fs.mkdirSync(EKRAN, { recursive: true }); await bekle(300); await sayfa.screenshot({ path: path.join(EKRAN, `${ad}.png`) }); } };
const hazir = () => sayfa.waitForFunction(() => document.body.dataset.model === 'hazir'
  && ['ready', 'paused', 'running'].includes(document.body.dataset.durum)
  && document.getElementById('kurulum').hidden, null, { timeout: 180000 });

try {
  console.log('1. Açılış (örnek model sunucuda yüklü)');
  await sayfa.goto(`http://127.0.0.1:${PORT}/`);
  await hazir();
  const ozet = await sw(() => {
    const m = window.swAnaliz.durum.model;
    return { parca: m.parts.length, eklem: m.joints.length, surucu: m.drivers.length,
      yay: m.parts.filter((p) => p.spring).map((p) => [p.id, p.role, p.spring.attach]) };
  });
  console.log('   ', JSON.stringify(ozet));
  dogrula(ozet.parca >= 10 && ozet.eklem >= 5, 'model parçaları ve mafsalları geldi');
  dogrula(ozet.surucu === 1, 'örnek motor hazır');
  await ekran('gercek-1-acilis');

  console.log('2. Oynat');
  await sayfa.click('.oynat-dugme');
  await sayfa.waitForFunction(() => window.swAnaliz.durum.sunucu.state === 'running');
  await sayfa.waitForFunction(() => (window.swAnaliz.kayit.son?.t || 0) > 0.6, null, { timeout: 240000 });
  const k = await sw(() => ({ t: window.swAnaliz.kayit.son.t, n: window.swAnaliz.kayit.kareler.length }));
  dogrula(k.t > 0.6, `benzetim ilerliyor (t = ${k.t.toFixed(2)} s, ${k.n} kare)`);
  await sayfa.click('.parca-satir[data-id="c7"]');
  await sayfa.waitForSelector('.yay-bolumu');
  await bekle(1500);
  await ekran('gercek-2-calisiyor');
  const canli = await sayfa.locator('.canli-hucre').allInnerTexts();
  console.log('    canlı değerler:', canli.join(' | ').replace(/\s+/g, ' '));
  dogrula(canli.length > 0, 'yay canlı değerleri gösteriliyor');
  await sayfa.click('.oynat-dugme');
  await sayfa.waitForFunction(() => window.swAnaliz.durum.sunucu.state === 'paused');

  console.log('3. Rol değiştir (Kol → Sabit) ve geri al');
  await sayfa.click('.parca-satir[data-id="c9"] .rol-cip');
  await sayfa.click('.rol-menu-oge:has-text("Sabit")');
  await sayfa.waitForFunction(() => window.swAnaliz.durum.parcalar.get('c9')?.role === 'fixed', null, { timeout: 120000 });
  await hazir();
  dogrula(true, 'rol değişti, model yeniden kuruldu');
  await sayfa.click('.parca-satir[data-id="c9"] .rol-cip');
  await sayfa.click('.rol-menu-oge:has-text("Hareketli")');
  await sayfa.waitForFunction(() => window.swAnaliz.durum.parcalar.get('c9')?.role === 'rigid', null, { timeout: 120000 });
  await hazir();

  console.log('4. Elle çek (kol)');
  // sürgü motorlu krankla sürüldüğü için elle çekilemez; serbest dönen kolu çek
  await sayfa.click('.arac[data-arac="elle"]');
  const nokta = await sw(() => window.swAnaliz.parcaNoktasi('c9'));
  dogrula(!!nokta, 'kolda tutma noktası bulundu');
  if (nokta) {
    const aci = () => sw(() => { const q = window.swAnaliz.sahne.parcalar.get('c9').grup.quaternion; return 2 * Math.acos(Math.min(1, Math.abs(q.w))); });
    const a0 = await aci();
    await sayfa.mouse.move(nokta.x, nokta.y);
    await sayfa.mouse.down();
    for (let i = 1; i <= 10; i++) { await sayfa.mouse.move(nokta.x, nokta.y + i * 5); await bekle(150); }
    await bekle(6000);
    const a1 = await aci();
    await ekran('gercek-3-elle-cek');
    await sayfa.mouse.up();
    dogrula(Math.abs(a1 - a0) > 0.01, `kol fareyi izledi (Δaçı = ${((a1 - a0) * 180 / Math.PI).toFixed(1)}°)`);
  }
  await sayfa.click('.arac[data-arac="sec"]');
  if (await sw(() => window.swAnaliz.durum.sunucu.state === 'running')) await sayfa.click('.oynat-dugme');

  console.log('5. Hassasiyet ve sıfırla');
  await sayfa.click('#dok .ikon-dugme[aria-label="Sıfırla"]');
  await sayfa.waitForFunction(() => window.swAnaliz.kayit.son?.t === 0, null, { timeout: 120000 });
  dogrula(true, 'sıfırlandı');

  const hatalar = gelen.filter((m) => m.t === 'toast' && m.level === 'error').map((m) => m.text);
  dogrula(hatalar.length === 0, `sunucudan hata bildirimi yok ${hatalar.length ? JSON.stringify(hatalar) : ''}`);
  const uyarilar = gelen.filter((m) => m.t === 'toast').map((m) => `${m.level}: ${m.text}`);
  if (uyarilar.length) console.log('    bildirimler:', uyarilar.slice(0, 12));
  dogrula(konsol.length === 0, `konsol hatası yok ${konsol.length ? JSON.stringify(konsol.slice(0, 5)) : ''}`);
} catch (e) {
  console.error(e);
  hata++;
  await ekran('gercek-hata');
} finally {
  await tarayici.close();
}
console.log(hata ? `BAŞARISIZ: ${hata}` : 'TAMAM');
process.exit(hata ? 1 : 0);

// WebSocket istemcisi: otomatik yeniden bağlanma, tür ('t') bazlı dağıtım.
import { olay, durum } from './ortak.js';

export class Baglanti {
  constructor(adres) {
    this.adres = adres || Baglanti.varsayilanAdres();
    this.ws = null;
    this.bekleme = 400;
    this.zamanlayici = null;
    this.ilkBaglanti = true;
  }

  static varsayilanAdres() {
    const q = new URLSearchParams(location.search).get('ws');
    if (q) return q;
    const proto = location.protocol === 'https:' ? 'wss' : 'ws';
    const host = location.host || '127.0.0.1:8765';
    return `${proto}://${host}/ws`;
  }

  baglan() {
    clearTimeout(this.zamanlayici);
    let ws;
    try {
      ws = new WebSocket(this.adres);
    } catch (e) {
      this._yenidenDene();
      return;
    }
    this.ws = ws;
    ws.onopen = () => {
      this.bekleme = 400;
      durum.bagli = true;
      olay.emit('baglanti', { acik: true, ilk: this.ilkBaglanti });
      this.ilkBaglanti = false;
    };
    ws.onmessage = (e) => {
      let m;
      try { m = JSON.parse(e.data); } catch { return; }
      if (m && typeof m.t === 'string') olay.emit(`ws:${m.t}`, m);
    };
    ws.onclose = () => {
      if (this.ws !== ws) return;
      this.ws = null;
      if (durum.bagli || this.ilkBaglanti) {
        durum.bagli = false;
        olay.emit('baglanti', { acik: false });
      }
      this._yenidenDene();
    };
    ws.onerror = () => { /* onclose ardından gelir */ };
  }

  _yenidenDene() {
    clearTimeout(this.zamanlayici);
    this.zamanlayici = setTimeout(() => this.baglan(), this.bekleme);
    this.bekleme = Math.min(this.bekleme * 1.6, 4000);
  }

  /** İleti yollar; bağlı değilse false döner. */
  gonder(msg) {
    if (!this.ws || this.ws.readyState !== WebSocket.OPEN) return false;
    this.ws.send(JSON.stringify(msg));
    return true;
  }
}

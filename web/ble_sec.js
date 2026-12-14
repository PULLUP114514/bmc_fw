(() => {
  'use strict';
  const enc = new TextEncoder();
  const dec = new TextDecoder();
  const STORE_KEY = 'epass_ble_bonds_v1';
  const OP = {
    HELLO: 0x01, RESUME_INIT: 0x10, RESUME_ACK: 0x11, RESUME_FIN: 0x12, AUTH_OK: 0x13,
    PAIR_INIT: 0x20, PAIR_COMMIT: 0x21, PAIR_NONCE: 0x22, PAIR_REVEAL: 0x23,
    PAIR_CONFIRM: 0x24, PAIR_STATUS: 0x25, ERROR: 0x7f,
  };
  const MODE = { QR: 1, NC: 2, RESCUE: 3 };
  const ERR = {
    1: 'pairing_closed', 2: 'rescue_inactive', 3: 'auth_failed', 4: 'unknown_bond',
    5: 'user_rejected', 6: 'timeout', 7: 'rate_limited', 8: 'bad_packet',
  };

  const uuid = n => `6e4000${n.toString(16).padStart(2, '0')}-b5a3-f393-e0a9-e50e24dcca9e`;
  const toBytes = v => v instanceof Uint8Array ? v : new Uint8Array(v.buffer, v.byteOffset || 0, v.byteLength);
  const concat = (...arrs) => {
    const out = new Uint8Array(arrs.reduce((s, a) => s + a.length, 0));
    let off = 0;
    for (const a of arrs) { out.set(a, off); off += a.length; }
    return out;
  };
  const hexOf = bytes => Array.from(bytes, b => b.toString(16).padStart(2, '0')).join('');
  const fromHex = hex => {
    const out = new Uint8Array(hex.length / 2);
    for (let i = 0; i < out.length; i++) out[i] = parseInt(hex.slice(i * 2, i * 2 + 2), 16);
    return out;
  };
  const eq = (a, b) => a.length === b.length && a.every((v, i) => v === b[i]);
  const le32 = n => { const b = new Uint8Array(4); new DataView(b.buffer).setUint32(0, n >>> 0, true); return b; };
  const readLe32 = (b, off = 0) => new DataView(b.buffer, b.byteOffset + off, 4).getUint32(0, true);

  function loadBonds() {
    try {
      const raw = globalThis.localStorage?.getItem(STORE_KEY);
      if (!raw) return {};
      const parsed = JSON.parse(raw);
      return (parsed && typeof parsed.bonds === 'object' && parsed.bonds) || {};
    } catch (_) { return {}; }
  }
  function saveBonds(bonds) {
    try { globalThis.localStorage?.setItem(STORE_KEY, JSON.stringify({ version: 1, bonds })); } catch (_) {}
  }
  function getBond(id) { return loadBonds()[id.toLowerCase()] || null; }
  function putBond(id, rec) { const b = loadBonds(); b[id.toLowerCase()] = rec; saveBonds(b); }
  function deleteBond(id) { const b = loadBonds(); delete b[id.toLowerCase()]; saveBonds(b); }

  function parsePairQr(url) {
    const u = new URL(url.trim());
    if (u.protocol !== 'https:' || u.hostname !== 'epnext.iccmc.cc' || u.pathname !== '/pair') throw Error('无效的配对链接');
    const p = new URLSearchParams(u.hash.slice(1));
    if (p.get('v') !== '1' || p.get('mode') !== 'ble' || p.has('url') || p.has('psk')) throw Error('不是有效的 mode=ble 配对码');
    const id = (p.get('id') || '').toLowerCase();
    if (!/^[0-9a-f]{12}$/.test(id)) throw Error('配对码设备 ID 无效');
    const t = p.get('ticket') || '';
    if (t.length !== 22) throw Error('配对码 ticket 长度无效');
    const b64 = t.replace(/-/g, '+').replace(/_/g, '/') + '==';
    const bin = atob(b64);
    if (bin.length !== 16) throw Error('配对码 ticket 解码失败');
    const ticket = Uint8Array.from(bin, c => c.charCodeAt(0));
    return { id, ticket };
  }

  async function sha256(bytes) { return new Uint8Array(await crypto.subtle.digest('SHA-256', bytes)); }
  async function hmacSha256(keyBytes, msg) {
    const k = await crypto.subtle.importKey('raw', keyBytes, { name: 'HMAC', hash: 'SHA-256' }, false, ['sign']);
    return new Uint8Array(await crypto.subtle.sign('HMAC', k, msg));
  }
  async function hkdfSha256(salt, ikm, info, len) {
    const prk = await hmacSha256(salt.length ? salt : new Uint8Array(32), ikm);
    const blocks = [];
    let prev = new Uint8Array(0), total = 0, c = 1;
    while (total < len) {
      prev = await hmacSha256(prk, concat(prev, info, new Uint8Array([c++])));
      blocks.push(prev);
      total += prev.length;
    }
    return concat(...blocks).subarray(0, len);
  }
  async function p256Keygen() {
    const kp = await crypto.subtle.generateKey({ name: 'ECDH', namedCurve: 'P-256' }, true, ['deriveBits']);
    const pub = new Uint8Array(await crypto.subtle.exportKey('raw', kp.publicKey));
    return { priv: kp.privateKey, pub };
  }
  async function p256Ecdh(priv, peerPub) {
    if (peerPub.length !== 65 || peerPub[0] !== 0x04) throw Error('无效的 P-256 公钥');
    const peer = await crypto.subtle.importKey('raw', peerPub, { name: 'ECDH', namedCurve: 'P-256' }, false, []);
    return new Uint8Array(await crypto.subtle.deriveBits({ name: 'ECDH', public: peer }, priv, 256));
  }
  async function importAes(key16, usage) {
    return crypto.subtle.importKey('raw', key16, 'AES-GCM', false, [usage]);
  }

  class SessionCipher {
    constructor(kC2sKey, kS2cKey, connSalt) {
      this.kC2s = kC2sKey; this.kS2c = kS2cKey; this.salt = connSalt;
      this.c2sSeq = new Map(); this.s2cSeq = new Map(); this.s2cCache = new Map();
    }
    static async create(kC2s, kS2c, salt) {
      return new SessionCipher(await importAes(kC2s, 'encrypt'), await importAes(kS2c, 'decrypt'), salt.slice());
    }
    _nonceAad(dir, chrId, seq) {
      const s = le32(seq);
      return { nonce: concat(new Uint8Array([dir, chrId, 0, 0]), this.salt, s), aad: concat(new Uint8Array([dir, chrId]), s) };
    }
    async sealC2s(chrId, plain) {
      const seq = (this.c2sSeq.get(chrId) || 0) + 1;
      const { nonce, aad } = this._nonceAad(0, chrId, seq);
      const ct = new Uint8Array(await crypto.subtle.encrypt({ name: 'AES-GCM', iv: nonce, additionalData: aad, tagLength: 128 }, this.kC2s, plain));
      this.c2sSeq.set(chrId, seq);
      return concat(le32(seq), ct);
    }
    async openS2c(chrId, raw, allowCachedRepeat = false) {
      const pkt = toBytes(raw);
      if (pkt.length < 20) throw Error('AEAD 帧过短');
      const seq = readLe32(pkt, 0);
      if (!seq || seq === 0xffffffff) throw Error('AEAD 序号无效');
      const cached = this.s2cCache.get(chrId);
      if (allowCachedRepeat && cached && cached.seq === seq) {
        if (eq(cached.raw, pkt)) return cached.plain.slice();
        throw Error('AEAD 重放且密文被篡改');
      }
      if (seq <= (this.s2cSeq.get(chrId) || 0)) throw Error(`AEAD 序号回退 (${seq})`);
      const { nonce, aad } = this._nonceAad(1, chrId, seq);
      const plain = new Uint8Array(await crypto.subtle.decrypt({ name: 'AES-GCM', iv: nonce, additionalData: aad, tagLength: 128 }, this.kS2c, pkt.subarray(4)));
      this.s2cSeq.set(chrId, seq);
      if (allowCachedRepeat) this.s2cCache.set(chrId, { seq, raw: pkt.slice(), plain: plain.slice() });
      return plain;
    }
  }

  function checkError(pkt) {
    if (pkt.length >= 2 && pkt[0] === OP.ERROR) {
      const err = new Error(`BLE 认证错误：${ERR[pkt[1]] || '0x' + pkt[1].toString(16)}`);
      err.authCode = pkt[1];
      throw err;
    }
  }

  async function authenticate(service, opts = {}) {
    if (!crypto.subtle) throw Error('当前页面不支持 WebCrypto，请使用 HTTPS 或 localhost');
    const auth = await service.getCharacteristic(uuid(10));
    const queue = [];
    let waiter = null;
    const onAuth = e => {
      const bytes = toBytes(e.target.value).slice();
      if (waiter) { const r = waiter; waiter = null; r(bytes); } else queue.push(bytes);
    };
    auth.addEventListener('characteristicvaluechanged', onAuth);
    await auth.startNotifications();
    const nextAuth = (timeoutMs = 15000) => new Promise((resolve, reject) => {
      if (queue.length) return resolve(queue.shift());
      const timer = setTimeout(async () => {
        waiter = null;
        try { resolve(toBytes(await auth.readValue()).slice()); } catch (e) { reject(e); }
      }, timeoutMs);
      waiter = bytes => { clearTimeout(timer); resolve(bytes); };
    });
    const exchange = async (payload, timeoutMs = 15000) => {
      queue.length = 0;
      await auth.writeValueWithResponse(payload);
      return nextAuth(timeoutMs);
    };
    const cleanupAuth = () => auth.removeEventListener('characteristicvaluechanged', onAuth);
    try {
      const helloBytes = toBytes(await auth.readValue());
      const hello = JSON.parse(dec.decode(helloBytes));
      if ((hello.v ?? hello.ver) !== 1 || !hello.id) throw Error('无效的设备 HELLO 响应');
      const devId = String(hello.id).toLowerCase();
      hello.id = devId;
      hello.alias = String(('name' in hello ? hello.name : hello.alias) || '');
      hello.default_name = String(hello.default_name || `EPASS-${devId.slice(-4).toUpperCase()}`);
      const devMac = fromHex(devId);

      let bond = getBond(devId);
      if (bond) {
        try {
          const { priv, pub: pkC } = await p256Keygen();
          const nc = crypto.getRandomValues(new Uint8Array(16));
          const bondId = fromHex(bond.bond_id);
          const ltk = fromHex(bond.ltk);
          const ack = await exchange(concat(new Uint8Array([OP.RESUME_INIT, 1]), bondId, nc, pkC));
          checkError(ack);
          if (ack.length !== 103 || ack[0] !== OP.RESUME_ACK || ack[1] !== 0) throw Error('无效的 RESUME_ACK');
          const salt = ack.subarray(2, 6), ns = ack.subarray(6, 22), pkS = ack.subarray(22, 87), tagS = ack.subarray(87, 103);
          const z = await p256Ecdh(priv, pkS);
          const okm = await hkdfSha256(concat(nc, ns), concat(z, ltk), concat(enc.encode('epass-ble-resume-v1'), devMac, bondId, pkC, pkS, salt), 64);
          const kC2s = okm.subarray(0, 16), kS2c = okm.subarray(16, 32), kConf = okm.subarray(32, 64);
          const expS = (await hmacSha256(kConf, concat(enc.encode('S2C'), nc, ns))).subarray(0, 16);
          if (!eq(expS, tagS)) throw Error('设备认证校验失败');
          const tagC = (await hmacSha256(kConf, concat(enc.encode('C2S'), nc, ns))).subarray(0, 16);
          const okPkt = await exchange(concat(new Uint8Array([OP.RESUME_FIN]), tagC));
          checkError(okPkt);
          if (okPkt.length !== 2 || okPkt[0] !== OP.AUTH_OK || okPkt[1] !== 0) throw Error('无效的 AUTH_OK');
          bond.alias = hello.alias || '';
          bond.default_name = hello.default_name || bond.default_name;
          putBond(devId, bond);
          const cipher = await SessionCipher.create(kC2s, kS2c, salt);
          return { hello, cipher, bond, cleanupAuth };
        } catch (err) {
          if (err.authCode === 4) { deleteBond(devId); bond = null; } else throw err;
        }
      }

      let mode = null, ticket = null;
      if (opts.qrUrl) {
        const qr = parsePairQr(opts.qrUrl);
        if (qr.id !== devId) throw Error('配对二维码与所选设备不匹配');
        mode = MODE.QR; ticket = qr.ticket;
      } else if (hello.rescue) {
        mode = MODE.RESCUE;
      } else if (hello.pairable) {
        mode = MODE.NC;
      } else {
        throw Error('设备尚未配对：请在设备「设置 → 蓝牙与设备 → 配对新设备」开启配对，或长按电源键 5 秒进入齿轮救援态。');
      }

      const nameBytes = enc.encode((opts.clientName || 'web-console').slice(0, 24));
      const { priv, pub: pkC } = await p256Keygen();
      const commitPkt = await exchange(concat(new Uint8Array([OP.PAIR_INIT, 1, mode]), pkC, new Uint8Array([nameBytes.length]), nameBytes));
      checkError(commitPkt);
      if (commitPkt.length !== 99 || commitPkt[0] !== OP.PAIR_COMMIT || commitPkt[1] !== mode) throw Error('无效的 PAIR_COMMIT');
      const pkS = commitPkt.subarray(2, 67), commit = commitPkt.subarray(67, 99);
      const nc = crypto.getRandomValues(new Uint8Array(16));
      const revealPkt = await exchange(concat(new Uint8Array([OP.PAIR_NONCE]), nc));
      checkError(revealPkt);
      if (revealPkt.length !== 17 || revealPkt[0] !== OP.PAIR_REVEAL) throw Error('无效的 PAIR_REVEAL');
      const ns = revealPkt.subarray(1, 17);
      const expCommit = await sha256(concat(enc.encode('epass-ble-commit-v1'), pkS, pkC, ns));
      if (!eq(expCommit, commit)) throw Error('PAIR 承诺校验失败');

      const z = await p256Ecdh(priv, pkS);
      const ikm = mode === MODE.QR ? concat(z, ticket) : z;
      const okm = await hkdfSha256(concat(nc, ns), ikm, concat(enc.encode('epass-ble-pair-v1'), new Uint8Array([mode]), devMac, pkC, pkS), 100);
      const ltk = okm.subarray(0, 32), kC2s = okm.subarray(32, 48), kS2c = okm.subarray(48, 64), kConf = okm.subarray(64, 96), salt = okm.subarray(96, 100);

      if (mode === MODE.NC && opts.onNcCode) {
        const h = await sha256(concat(enc.encode('epass-ble-nc-v1'), devMac, pkC, pkS, nc, ns));
        const code = String(new DataView(h.buffer, h.byteOffset, 4).getUint32(0, false) % 1000000).padStart(6, '0');
        opts.onNcCode(code, hello);
      } else if (mode === MODE.RESCUE && opts.onRescueWait) {
        opts.onRescueWait(hello);
      }

      const tagC = (await hmacSha256(kConf, concat(enc.encode('PAIR-C2S'), nc, ns))).subarray(0, 16);
      let statusPkt = await exchange(concat(new Uint8Array([OP.PAIR_CONFIRM]), new Uint8Array(8), tagC));
      checkError(statusPkt);
      const deadline = Date.now() + 35000;
      while (statusPkt.length === 2 && statusPkt[0] === OP.PAIR_STATUS && statusPkt[1] === 1) {
        if (Date.now() > deadline) throw Error('等待设备端配对确认超时');
        statusPkt = await nextAuth(1000);
        checkError(statusPkt);
      }
      if (statusPkt.length !== 26 || statusPkt[0] !== OP.PAIR_STATUS || statusPkt[1] !== 0) throw Error('无效的 PAIR_STATUS');
      const bondId = statusPkt.subarray(2, 10), tagS = statusPkt.subarray(10, 26);
      const expS = (await hmacSha256(kConf, concat(enc.encode('PAIR-S2C'), bondId, nc, ns))).subarray(0, 16);
      if (!eq(expS, tagS)) throw Error('PAIR 设备确认校验失败');

      const record = {
        device_id: devId, bond_id: hexOf(bondId), ltk: hexOf(ltk),
        alias: hello.alias || '', default_name: hello.default_name || `EPASS-${devId.slice(-4).toUpperCase()}`,
        paired_at: new Date().toISOString(),
      };
      putBond(devId, record);
      const cipher = await SessionCipher.create(kC2s, kS2c, salt);
      return { hello, cipher, bond: record, cleanupAuth };
    } catch (err) {
      cleanupAuth();
      throw err;
    }
  }

  globalThis.EpassBleSec = { uuid, authenticate, getBond, putBond, deleteBond, parsePairQr, SessionCipher, sha256, hmacSha256, hkdfSha256, p256Keygen, p256Ecdh, OP, MODE };
})();

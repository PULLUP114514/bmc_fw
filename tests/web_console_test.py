"""Run with a local HTTP server; tests use a simulated GATT peer, not hardware."""
import tempfile
import unittest
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
MOCK = r'''
(() => {
 const encoder = new TextEncoder();
 const decoder = new TextDecoder();
 const api = { commands: [], completed: [], writes: [], active: 0, maxActive: 0, connects: 0, oldChars: [], replies: {}, traceLength: 10, disconnectOn: null };
 const defaults = {
  status: 'OK mode=spl held=0 spi=ESP_OK page=45 cache=45 cache_miss=7 unexpected=0 queue=ESP_OK uart=24680 lost=0 log=1024 ble_drop=0 heap_free=65536 heap_largest=32768 reset_reason=1',
  'power-status': 'OK state=1 armed=1 mainsys=1 epoch=3 boot_attempts=2 key_gpio=9 key_level=1 key_stable=0 key_released=1 key_edges=4 bat_valid=1 bat_mv=4012 bat_filt_mv=4000 bat_soc=62 bat_age_ms=1250 sleep=awake sleep_error=0 wake=0 wake_pins=0x0 sleep_block=lifecycle_or_key',
  'charger-status': 'OK verified=1 enabled=1 input_ma=500 charge_ma=480 voltage_mv=4208 pre_ma=120 term_ma=60 vbus=dcp chg=fast pg=1 thermal=0 fault=0x00 latched=0x10',
  'pm-status': 'OK mode=modem min_mhz=160 max_mhz=160 cpu_mhz=160 apb_mhz=80 boot_lock=0 boot_error=ESP_OK bt_sleep=1 light_sleep=0 result=ESP_OK',
  'ble-adv-status': 'OK mode=slow policy=auto connected=1 advertising=0 active_min_us=0 active_max_us=0 next_min_us=250000 next_max_us=500000 pending=0 apply=next_advertise',
  'ota-status': 'OK pending=0 requested=0 stage=0 state=0 session=0 ack=0 consumed=0 durable=0 error=0',
  'wifi-status': 'OK {"mode":"sta","state":"connected","ssid":"Lab WiFi","ip":"192.168.1.42","error":0,"token":"private-token-123","password":"private-password-456"}'
 };
 const cat = (...a) => { const o = new Uint8Array(a.reduce((s, x) => s + x.length, 0)); let p = 0; for (const x of a) { o.set(x, p); p += x.length; } return o; };
 const le32 = n => { const b = new Uint8Array(4); new DataView(b.buffer).setUint32(0, n >>> 0, true); return b; };
 const hexOf = b => Array.from(b, x => x.toString(16).padStart(2, '0')).join('');
 const hmac256 = async (k, m) => new Uint8Array(await crypto.subtle.sign('HMAC', await crypto.subtle.importKey('raw', k, { name: 'HMAC', hash: 'SHA-256' }, false, ['sign']), m));
 const hkdf256 = async (salt, ikm, info, len) => {
  const prk = await hmac256(salt, ikm);
  const out = []; let prev = new Uint8Array(0), tot = 0, c = 1;
  while (tot < len) { prev = await hmac256(prk, cat(prev, info, new Uint8Array([c++]))); out.push(prev); tot += prev.length; }
  return cat(...out).subarray(0, len);
 };
 const devId = '020000001234', devMac = Uint8Array.from([2, 0, 0, 0, 0x12, 0x34]);
 const bonds = new Map();
 let sess = null, hs = null;
 const mkSession = async (kC2s, kS2c, salt) => ({
  c2sKey: await crypto.subtle.importKey('raw', kC2s, 'AES-GCM', false, ['decrypt']),
  s2cKey: await crypto.subtle.importKey('raw', kS2c, 'AES-GCM', false, ['encrypt']),
  salt: salt.slice(), c2sSeq: { 2: 0, 4: 0 }, s2cSeq: { 3: 0, 4: 0, 5: 0 },
 });
 const sealS2c = async (s, id, pt) => {
  const q = ++s.s2cSeq[id], ql = le32(q), iv = cat(new Uint8Array([1, id, 0, 0]), s.salt, ql), aad = cat(new Uint8Array([1, id]), ql);
  const ct = new Uint8Array(await crypto.subtle.encrypt({ name: 'AES-GCM', iv, additionalData: aad, tagLength: 128 }, s.s2cKey, pt));
  return cat(ql, ct);
 };
 const openC2s = async (s, id, raw) => {
  const p = new Uint8Array(raw.buffer || raw, raw.byteOffset || 0, raw.byteLength);
  const q = new DataView(p.buffer, p.byteOffset, 4).getUint32(0, true);
  if (q !== ++s.c2sSeq[id]) throw Error('bad c2s seq');
  const ql = le32(q), iv = cat(new Uint8Array([0, id, 0, 0]), s.salt, ql), aad = cat(new Uint8Array([0, id]), ql);
  return new Uint8Array(await crypto.subtle.decrypt({ name: 'AES-GCM', iv, additionalData: aad, tagLength: 128 }, s.c2sKey, p.subarray(4)));
 };
 const toView = u8 => { const padded = new Uint8Array(u8.length + 4); padded.set(u8, 2); return new DataView(padded.buffer, 2, u8.length); };
 async function operation(fn) {
  api.active++; api.maxActive = Math.max(api.maxActive, api.active);
  try { await new Promise(r => setTimeout(r, 5)); return await fn(); } finally { api.active--; }
 }
 class Characteristic extends EventTarget {
  constructor(id) { super(); this.id = id; this.value = toView(new Uint8Array(0)); this.response = 'OK ready'; this.reads = 0; this.authReply = null; this.mySess = null; }
  async startNotifications() { return operation(() => this); }
  async readValue() { return operation(async () => {
   if (!device.gatt.connected) throw new DOMException('Disconnected', 'NetworkError');
   if (this.id === 10) {
    const out = this.authReply || encoder.encode(JSON.stringify({ v: 1, id: devId, model: 'ePass NEXT', name: '', pairable: true, rescue: true, app_ready: true }));
    return toView(out);
   }
   if (this.reads++ === 0) return toView(await sealS2c(sess, 4, encoder.encode('BUSY command')));
   api.completed.push(this.command);
   return toView(await sealS2c(sess, 4, encoder.encode(this.response)));
  }); }
  async writeValueWithResponse(bytes) { return operation(async () => {
   if (!device.gatt.connected) throw new DOMException('Disconnected', 'NetworkError');
   const data = new Uint8Array(bytes.buffer || bytes, bytes.byteOffset || 0, bytes.byteLength);
   if (this.id === 10) {
    const op = data[0];
    const emitA = b => { this.authReply = b; this.value = toView(b); this.dispatchEvent(new Event('characteristicvaluechanged')); };
    if (op === 0x20) {
     const mode = data[2], pkC = data.subarray(3, 68), kp = await crypto.subtle.generateKey({ name: 'ECDH', namedCurve: 'P-256' }, true, ['deriveBits']);
     const pkS = new Uint8Array(await crypto.subtle.exportKey('raw', kp.publicKey)), ns = crypto.getRandomValues(new Uint8Array(16));
     const cmt = new Uint8Array(await crypto.subtle.digest('SHA-256', cat(encoder.encode('epass-ble-commit-v1'), pkS, pkC, ns)));
     hs = { mode, pkC, kp, pkS, ns }; emitA(cat(new Uint8Array([0x21, mode]), pkS, cmt));
    } else if (op === 0x22) {
     hs.nc = data.subarray(1, 17); emitA(cat(new Uint8Array([0x23]), hs.ns));
    } else if (op === 0x24) {
     const peer = await crypto.subtle.importKey('raw', hs.pkC, { name: 'ECDH', namedCurve: 'P-256' }, false, []);
     const z = new Uint8Array(await crypto.subtle.deriveBits({ name: 'ECDH', public: peer }, hs.kp.privateKey, 256));
     const okm = await hkdf256(cat(hs.nc, hs.ns), z, cat(encoder.encode('epass-ble-pair-v1'), new Uint8Array([hs.mode]), devMac, hs.pkC, hs.pkS), 100);
     const ltk = okm.subarray(0, 32), kC2s = okm.subarray(32, 48), kS2c = okm.subarray(48, 64), kConf = okm.subarray(64, 96), salt = okm.subarray(96, 100);
     const bid = Uint8Array.from([1, 2, 3, 4, 5, 6, 7, 8]);
     bonds.set(hexOf(bid), ltk.slice());
     sess = await mkSession(kC2s, kS2c, salt);
     this.mySess = sess;
     const tagS = (await hmac256(kConf, cat(encoder.encode('PAIR-S2C'), bid, hs.nc, hs.ns))).subarray(0, 16);
     emitA(cat(new Uint8Array([0x25, 0]), bid, tagS));
    } else if (op === 0x10) {
     const bid = data.subarray(2, 10), nc = data.subarray(10, 26), pkC = data.subarray(26, 91), ltk = bonds.get(hexOf(bid));
     if (!ltk) { emitA(new Uint8Array([0x7f, 4])); return; }
     const kp = await crypto.subtle.generateKey({ name: 'ECDH', namedCurve: 'P-256' }, true, ['deriveBits']);
     const pkS = new Uint8Array(await crypto.subtle.exportKey('raw', kp.publicKey)), ns = crypto.getRandomValues(new Uint8Array(16)), salt = crypto.getRandomValues(new Uint8Array(4));
     const peer = await crypto.subtle.importKey('raw', pkC, { name: 'ECDH', namedCurve: 'P-256' }, false, []);
     const z = new Uint8Array(await crypto.subtle.deriveBits({ name: 'ECDH', public: peer }, kp.privateKey, 256));
     const okm = await hkdf256(cat(nc, ns), cat(z, ltk), cat(encoder.encode('epass-ble-resume-v1'), devMac, bid, pkC, pkS, salt), 64);
     hs = { nc, ns, kC2s: okm.subarray(0, 16), kS2c: okm.subarray(16, 32), kConf: okm.subarray(32, 64), salt };
     const tagS = (await hmac256(hs.kConf, cat(encoder.encode('S2C'), nc, ns))).subarray(0, 16);
     emitA(cat(new Uint8Array([0x11, 0]), salt, ns, pkS, tagS));
    } else if (op === 0x12) {
     sess = await mkSession(hs.kC2s, hs.kS2c, hs.salt);
     this.mySess = sess;
     emitA(new Uint8Array([0x13, 0]));
    }
    return;
   }
   const plain = await openC2s(sess, this.id, data);
   if (this.id === 2) { api.writes.push(Array.from(plain)); return; }
   const cmd = decoder.decode(plain); api.commands.push(cmd); this.reads = 0;
   this.command = cmd;
   this.response = api.replies[cmd] ?? defaults[cmd] ?? `OK ${cmd}: ESP_OK`;
   if (cmd.startsWith('ble-pass-') && !(cmd in api.replies)) {
    const pass = api.pass ??= { mode:'auto', configured:false, enabled:false, confirmed:false, rf:'off' };
    if (cmd === 'ble-pass-enable on confirm') pass.confirmed = pass.enabled = true;
    if (cmd === 'ble-pass-enable on' && pass.confirmed) pass.enabled = true;
    if (cmd === 'ble-pass-enable off') pass.enabled = false;
    if (cmd === 'ble-pass-mode awake') pass.mode = 'awake';
    if (/^ble-pass-commit \d+$/.test(cmd)) pass.configured = true;
    this.response = 'OK ' + JSON.stringify(pass);
   }
   if (cmd.startsWith('trace ') && !(cmd in api.replies)) {
    const start = Number(cmd.split(' ')[1]);
    this.response = start >= api.traceLength ? 'OK end' : 'OK ' + Array.from({length: Math.min(8, api.traceLength - start)}, (_, i) => `${start + i} 00000003 4 00000000 00000001`).join('\n');
   }
   if (api.disconnectOn === cmd) setTimeout(() => device.gatt.disconnect(), 30);
   if (cmd === 'rescue-download') setTimeout(() => device.gatt.disconnect(), 350);
  }); }
  async emit(bytes) {
   const s = this.mySess || sess;
   const u8 = Uint8Array.from(bytes);
   const sealed = s ? await sealS2c(s, this.id, u8) : u8;
   this.value = toView(sealed);
   this.dispatchEvent(new Event('characteristicvaluechanged'));
  }
 }
 const device = new EventTarget(); device.name = 'EPASS-1234'; device.id = 'test-device-01';
 device.gatt = {
  connected: false,
  async connect() {
   this.connected = true; api.connects++;
   if (api.chars) { for (const c of Object.values(api.chars)) c.mySess = sess; api.oldChars.push(api.chars); }
   api.chars = Object.fromEntries([2,3,4,5,10].map(id => [id, new Characteristic(id)]));
   return { getPrimaryService: async () => ({ getCharacteristic: async u => api.chars[parseInt(u.slice(6, 8), 16)] }) };
  },
  disconnect() { this.connected = false; sessionStorage.setItem('mockGattDisconnected', 'yes'); device.dispatchEvent(new Event('gattserverdisconnected')); }
 };
 api.device = device;
 api.emit = (id, bytes) => api.chars[id].emit(bytes);
 Object.defineProperty(navigator, 'bluetooth', { configurable: true, value: { requestDevice: async options => { api.options = options; return device; } } });
 window.bleMock = api;
})();
'''

class WebConsoleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        candidates = [Path('/usr/bin/google-chrome'), Path('/usr/bin/chromium'), Path('/usr/bin/chromium-browser')]
        cache = Path.home() / '.cache/ms-playwright'
        if cache.is_dir():
            candidates.extend(sorted(cache.glob('chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell'), reverse=True))
            candidates.extend(sorted(cache.glob('chromium-*/chrome-linux*/chrome'), reverse=True))
        kwargs = {'headless': True, 'args': ['--no-sandbox', '--disable-dev-shm-usage']}
        for cand in candidates:
            if cand.exists():
                kwargs['executable_path'] = str(cand)
                break
        cls.browser = cls.pw.chromium.launch(**kwargs)
        (ROOT / 'build/web-test').mkdir(parents=True, exist_ok=True)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        self.context = self.browser.new_context(viewport={'width': 1480, 'height': 1040}, accept_downloads=True)
        self.page = self.context.new_page()
        self.errors = []
        self.page.on('pageerror', lambda error: self.errors.append(str(error)))
        self.page.add_init_script(MOCK)
        self.page.goto('http://127.0.0.1:8877/', wait_until='networkidle')

    def tearDown(self):
        self.context.close()
        self.assertEqual(self.errors, [])

    def connect(self):
        before = self.page.evaluate("bleMock.completed.filter(x=>x==='log-replay').length")
        self.page.click('#connectBtn')
        self.page.wait_for_function("before => bleMock.completed.filter(x=>x==='log-replay').length > before", arg=before)
        self.assertEqual(self.page.locator('#connectionState').inner_text(), '已连接')

    def refresh(self, last_command='wifi-status'):
        before = self.page.evaluate('(cmd) => bleMock.completed.filter(x=>x===cmd).length', last_command)
        self.page.click('#refreshBtn')
        self.page.wait_for_function('([cmd, before]) => bleMock.completed.filter(x=>x===cmd).length > before', arg=[last_command, before])

    def test_streetpass_first_activation(self):
        self.connect()
        page = self.page
        page.set_default_timeout(5000)
        page.click('#streetpassDetails summary')
        page.click('#spEnableBtn')
        page.wait_for_selector('#spNotice[open]')
        self.assertIn('请文明用语', page.inner_text('#spNotice'))
        self.assertEqual(page.locator('#spNotice strong').count(), 4)
        self.assertEqual(page.locator('#spNotice strong').first.evaluate("el => getComputedStyle(el).color"),
                         'rgb(255, 119, 119)')
        self.assertEqual(page.evaluate('document.activeElement.value'), 'cancel')
        page.keyboard.press('Enter')
        page.wait_for_selector('#spNotice', state='hidden')
        self.assertFalse(page.evaluate("bleMock.commands.some(c => c.startsWith('ble-pass-enable '))"))
        page.click('#spEnableBtn')
        page.click('#spNotice button[value=confirm]')
        page.wait_for_selector('#spEnableBtn[aria-checked=true]')
        page.click('#spEnableBtn')
        page.wait_for_selector('#spEnableBtn[aria-checked=false]')
        page.click('#spEnableBtn')
        page.wait_for_selector('#spEnableBtn[aria-checked=true]')
        page.evaluate('bleMock.pass.enabled = false')
        page.click('#spEnableBtn')
        page.wait_for_selector('#spEnableBtn[aria-checked=false]')
        self.assertEqual(page.evaluate("bleMock.commands.filter(c => c.startsWith('ble-pass-enable '))"),
                         ['ble-pass-enable on confirm', 'ble-pass-enable off', 'ble-pass-enable on'])

    def test_streetpass_first_card(self):
        self.connect()
        page = self.page
        page.set_default_timeout(5000)
        page.click('#streetpassDetails summary')
        page.wait_for_selector('#spEnableBtn:enabled')
        page.select_option('#spModeSelect', 'awake')
        page.click('#spApplyModeBtn')
        page.wait_for_function("bleMock.completed.includes('ble-pass-mode awake')")
        page.fill('#spNameInput', '草稿')
        page.click('#spCommitBtn')
        page.wait_for_function("document.getElementById('spStateValue').textContent === '已配置 / off'")
        self.assertFalse(page.is_visible('#spNotice'))
        self.assertFalse(page.evaluate("bleMock.commands.some(c => c.startsWith('ble-pass-enable '))"))
        self.assertEqual(page.get_attribute('#spEnableBtn', 'aria-checked'), 'false')

    def test_streetpass_badges(self):
        self.page.click('#streetpassDetails summary')
        badges = self.page.locator('[data-sp-preset]')
        self.assertEqual(badges.count(), 24)
        canvas = self.page.locator('#spCanvas')
        images = set()
        for i in range(badges.count()):
            button = badges.nth(i)
            button.click()
            image = canvas.evaluate('c => c.toDataURL()')
            self.assertEqual(button.locator('canvas').evaluate('c => c.toDataURL()'), image)
            images.add(image)
        self.assertEqual(len(images), badges.count())
        canvas.click(position={'x': 2, 'y': 2})
        self.assertNotEqual(canvas.evaluate('c => c.toDataURL()'), image)
        badges.last.click()
        self.assertEqual(canvas.evaluate('c => c.toDataURL()'), image)

    def test_diagnostics_and_state_changes(self):
        self.connect()
        expected = {
            'powerStateValue': '运行中', 'armedValue': '已授权', 'mainsysValue': '开启',
            'epochValue': '3 / 2', 'keyValue': '9 / 1', 'keyDetailValue': '松开 / 是 / 4',
            'cacheMissValue': '7', 'heapValue': '64.0 KiB / 32.0 KiB',
            'otaPendingValue': '无待完成 / 否', 'wifiSsidValue': 'Lab WiFi',
            'wifiIpValue': '192.168.1.42',
        }
        for field, value in expected.items():
            self.assertEqual(self.page.locator('#' + field).text_content(), value)
        self.assertRegex(self.page.evaluate('bleMock.commands[0]'), r'^time \d{10} -?\d+$')
        self.assertEqual(self.page.evaluate('bleMock.commands.slice(1, 8)'), ['status', 'power-status', 'charger-status', 'pm-status', 'ble-adv-status', 'ota-status', 'wifi-status'])
        self.page.evaluate("""bleMock.replies['power-status'] = 'OK state=3 armed=0 mainsys=0 epoch=4 boot_attempts=3 key_gpio=9 key_level=0 key_stable=1 key_released=0 key_edges=5';
            bleMock.replies['ota-status'] = 'OK pending=1 requested=1 stage=2 state=3 session=42 ack=7 consumed=4096 durable=2048 error=0';""")
        self.refresh()
        self.assertEqual(self.page.locator('#powerStateValue').text_content(), '已关机')
        self.assertEqual(self.page.locator('#armedValue').text_content(), '未授权')
        self.assertEqual(self.page.locator('#mainsysValue').text_content(), '关闭')
        self.assertEqual(self.page.locator('#otaPendingValue').text_content(), '待完成 / 是')
        self.assertEqual(self.page.locator('#otaBytesValue').text_content(), '4.0 KiB / 2.0 KiB')
        self.assertIn('boot/reset', self.page.locator('#otaSupport').text_content())
        self.page.evaluate("bleMock.replies['ota-status'] = 'OK pending=0 requested=0 stage=0 state=0 session=42 ack=7 consumed=4096 durable=4096 error=0'")
        self.refresh()
        self.assertNotIn('boot/reset', self.page.locator('#otaSupport').text_content())
        self.assertEqual(self.page.evaluate('bleMock.maxActive'), 1)

    def test_missing_fields_old_firmware_and_reconnect(self):
        self.connect()
        self.page.click('#disconnectBtn')
        self.assertIn('历史快照', self.page.locator('#updatedAt').text_content())
        self.assertEqual(self.page.locator('#powerStateValue').text_content(), '运行中')
        self.page.evaluate("""bleMock.replies.status = 'OK mode=fel held=1 spi=ESP_OK future_field=99';
            for (const cmd of ['power-status', 'charger-status', 'pm-status', 'ble-adv-status', 'ota-status', 'wifi-status']) bleMock.replies[cmd] = 'ERROR unknown command';""")
        self.connect()
        self.assertEqual(self.page.locator('#modeValue').text_content(), 'FEL')
        self.assertEqual(self.page.locator('#resetValue').text_content(), '保持复位')
        for field in ['powerStateValue', 'wifiSsidValue', 'otaPendingValue', 'cacheMissValue', 'batterySocValue', 'chargeCurrentValue', 'ntcValue', 'pmModeValue', 'advModeValue']:
            self.assertEqual(self.page.locator('#' + field).text_content(), '—')
        for prefix in ['power', 'charger', 'pm', 'adv', 'ota', 'wifi']:
            self.assertIn('不支持', self.page.locator('#' + prefix + 'Support').text_content())
        self.assertTrue(self.page.locator('#applyPmBtn').is_disabled())
        self.assertTrue(self.page.locator('#applyAdvBtn').is_disabled())
        before = self.page.evaluate("bleMock.commands.filter(x => x !== 'status')")
        self.refresh('status')
        self.page.wait_for_timeout(200)
        self.assertEqual(self.page.evaluate("bleMock.commands.filter(x => x !== 'status')"), before)

    def test_discharge_runtime(self):
        self.connect()
        for seconds, age, text in [(9586, 100, '约 160 分钟'), (0, 0, '约 0 分钟'),
                                    (-1, 100, '—'), (9586, 6000, '—')]:
            data = f'OK bat_valid=1 bat_mv=3656 bat_filt_mv=3656 bat_soc=60 bat_age_ms={age} bat_tte_s={seconds} bat_est_ma=340'
            self.page.evaluate("data => bleMock.replies['power-status'] = data", data)
            self.refresh()
            self.assertEqual(self.page.locator('#runtimeValue').text_content(), text)
            self.assertEqual(self.page.locator('#estimatedMaValue').text_content(),
                             '340 mA' if text != '—' else '—')

    def test_charge_time_to_full(self):
        self.connect()
        self.assertEqual(self.page.locator('#chargeEtaValue').text_content(), '—')
        for seconds, text in [(2138, '约 36 分钟'), (0, '已充满'), (-1, '—')]:
            self.page.evaluate("seconds => bleMock.replies['power-status'] = 'OK bat_valid=1 bat_mv=4200 bat_filt_mv=4200 bat_soc=92 bat_age_ms=100 bat_ttf_s=' + seconds", seconds)
            self.refresh()
            self.assertEqual(self.page.locator('#chargeEtaValue').text_content(), text)

    def test_battery_charger_and_temperature_states(self):
        self.connect()
        expected = {'batteryVoltageValue': '4 V', 'batterySocValue': '62%', 'batteryRawValue': '4,012 mV',
                    'batteryAgeValue': '1.25 s', 'chargeCurrentValue': '480 mA', 'chargeStateValue': '快速充电',
                    'chargerInputValue': 'USB DCP', 'ntcValue': '未触发温度告警', 'chargeVoltageValue': '4.208 V',
                    'sleepPhaseValue': '运行中', 'sleepBlockValue': 'APP 未关机或按键未释放'}
        for field, value in expected.items():
            self.assertEqual(self.page.locator('#' + field).text_content(), value)
        self.assertIn('输入故障', self.page.locator('#chargerLatchedValue').text_content())
        self.assertIn('设定', self.page.locator('#chargeCurrentValue').locator('..').text_content())
        for fault, text in [('0x02', '偏热'), ('0x03', '偏冷'), ('0x05', '过冷'), ('0x06', '过热'), ('0x01', '未知 (1)')]:
            self.page.evaluate("fault => bleMock.replies['charger-status'] = `OK verified=1 enabled=1 charge_ma=480 chg=pre thermal=1 fault=${fault}`", fault)
            self.refresh()
            self.assertEqual(self.page.locator('#ntcValue').text_content(), text)
            self.assertEqual(self.page.locator('#thermalValue').text_content(), '正在限流降温')
        self.page.evaluate("bleMock.replies['charger-status'] = 'OK chg=idle'")
        self.refresh()
        self.assertEqual(self.page.locator('#ntcValue').text_content(), '—')
        self.assertEqual(self.page.locator('#chargeCurrentValue').text_content(), '—')

    def test_invalid_stale_and_missing_battery_samples(self):
        self.connect()
        for fields in ['bat_valid=0 bat_mv=0 bat_filt_mv=0 bat_soc=0 bat_age_ms=100',
                       'bat_valid=1 bat_mv=4000 bat_filt_mv=4000 bat_soc=62 bat_age_ms=6000',
                       'bat_valid=1 bat_mv=17 bat_filt_mv=4000 bat_soc=62 bat_age_ms=100',
                       'bat_valid=1 bat_mv=4000 bat_filt_mv=4000 bat_soc=101 bat_age_ms=100', '']:
            self.page.evaluate("fields => bleMock.replies['power-status'] = 'OK state=1 ' + fields", fields)
            self.refresh()
            self.assertEqual(self.page.locator('#batteryVoltageValue').text_content(), '—')
            self.assertEqual(self.page.locator('#batterySocValue').text_content(), '—')
        self.assertIn('需更新 BMC', self.page.locator('#batterySupport').text_content())
        self.page.evaluate("bleMock.replies['power-status'] = 'ERROR failed'")
        self.refresh()
        self.assertEqual(self.page.locator('#batterySupport').text_content(), '电池查询失败')

    def test_power_settings_and_failed_command(self):
        self.connect()
        self.page.click('#powerSettings > summary')
        self.assertEqual(self.page.locator('#pmMode').input_value(), 'modem')
        self.assertEqual(self.page.locator('#advMode').input_value(), 'auto')
        self.assertEqual(self.page.locator('#advModeValue').text_content(), '自动（慢速）')
        self.assertEqual(self.page.locator('#advActiveValue').text_content(), '已连接，广播暂停')
        self.assertEqual(self.page.locator('#advNextValue').text_content(), '250 ms–500 ms')
        self.page.select_option('#pmMode', 'balanced')
        self.refresh()
        self.assertEqual(self.page.locator('#pmMode').input_value(), 'balanced')
        self.assertNotIn('pm balanced', self.page.evaluate('bleMock.commands'))
        self.page.evaluate("bleMock.replies['pm balanced'] = 'ERROR cannot change mode'")
        self.page.click('#applyPmBtn')
        self.page.wait_for_function("document.getElementById('pmSupport').textContent.includes('设置失败')")
        self.assertEqual(self.page.locator('#pmModeValue').text_content(), '无线节能')
        self.page.evaluate("bleMock.replies['pm balanced'] = bleMock.replies['pm-status'] = 'OK mode=balanced min_mhz=80 max_mhz=160 cpu_mhz=80 apb_mhz=80 boot_lock=0 boot_error=ESP_OK bt_sleep=1 light_sleep=0'")
        self.page.click('#applyPmBtn')
        self.page.wait_for_function("document.getElementById('pmModeValue').textContent === '均衡'")
        self.page.select_option('#advMode', 'fast')
        self.page.evaluate("bleMock.replies['ble-adv fast'] = bleMock.replies['ble-adv-status'] = 'OK mode=fast policy=manual connected=1 advertising=0 next_min_us=30000 next_max_us=60000 pending=1'")
        self.page.click('#applyAdvBtn')
        self.page.wait_for_function("document.getElementById('advPendingValue').textContent === '等待下次广播'")
        self.page.select_option('#advMode', 'auto')
        self.page.evaluate("bleMock.replies['ble-adv auto'] = bleMock.replies['ble-adv-status'] = 'OK mode=fast policy=auto connected=1 advertising=0 next_min_us=30000 next_max_us=60000 pending=0'")
        self.page.click('#applyAdvBtn')
        self.page.wait_for_function("document.getElementById('advModeValue').textContent === '自动（快速）'")
        self.assertEqual(self.page.locator('#advNextValue').text_content(), '30 ms–60 ms')
        self.assertEqual(self.page.evaluate('bleMock.maxActive'), 1)
        self.page.screenshot(path=str(ROOT / 'build/web-test/power-settings.png'), full_page=True)
        self.page.click('#disconnectBtn')
        self.assertTrue(self.page.locator('#applyPmBtn').is_disabled())
        self.assertTrue(self.page.locator('#applyAdvBtn').is_disabled())

    def test_unknown_values_and_wifi_secrets_stay_private(self):
        self.page.evaluate("bleMock.replies['power-status'] = 'OK state=99 armed=9 future=hello'")
        self.connect()
        self.assertEqual(self.page.locator('#powerStateValue').text_content(), '未知 (99)')
        self.assertEqual(self.page.locator('#armedValue').text_content(), '—')
        self.assertEqual(self.page.locator('#epochValue').text_content(), '— / —')
        self.refresh()
        for secret in ['private-token-123', 'private-password-456']:
            self.assertNotIn(secret, self.page.locator('body').text_content())
            self.assertNotIn(secret, self.page.locator('#events').text_content())

    def test_trace_pagination_and_disconnect(self):
        self.connect()
        self.page.click('#readTraceBtn')
        self.page.wait_for_function("document.getElementById('traceCount').textContent === '10 条'")
        self.assertEqual(self.page.evaluate("bleMock.commands.filter(x=>x.startsWith('trace '))"), ['trace 0', 'trace 8', 'trace 10'])
        self.assertEqual(len(self.page.locator('#traceOutput').text_content().splitlines()), 10)
        self.page.evaluate("bleMock.disconnectOn = 'trace 8'; bleMock.commands = []")
        self.page.click('#readTraceBtn')
        self.page.wait_for_function("document.getElementById('connectionState').textContent === '未连接'")
        self.page.wait_for_timeout(200)
        self.assertEqual(self.page.evaluate("bleMock.commands.filter(x=>x.startsWith('trace '))"), ['trace 0', 'trace 8'])
        self.assertEqual(len(self.page.locator('#traceOutput').text_content().splitlines()), 8)
        self.assertIn('不完整', self.page.locator('#traceCount').text_content())
        self.assertTrue(self.page.locator('#readTraceBtn').is_disabled())

    def test_trace_caps_records_and_rejects_bad_pages(self):
        self.connect()
        self.page.evaluate('bleMock.traceLength = 300')
        self.page.click('#readTraceBtn')
        self.page.wait_for_function("document.getElementById('traceCount').textContent === '256 条'")
        self.assertNotIn('trace 256', self.page.evaluate('bleMock.commands'))
        self.assertEqual(len(self.page.locator('#traceOutput').text_content().splitlines()), 256)
        self.page.evaluate("bleMock.replies['trace 0'] = 'OK <img src=x onerror=alert(1)>'")
        self.page.click('#readTraceBtn')
        self.page.wait_for_function("document.getElementById('notice').textContent.includes('无法识别 SPI trace')")
        self.assertEqual(self.page.locator('img[src=x]').count(), 0)
        self.assertIn('已获取 0 条', self.page.locator('#traceCount').text_content())

    def test_ota_navigation_disconnects_ble(self):
        self.connect()
        self.page.locator('details.diagnostics').filter(has=self.page.locator('#openOtaBtn')).locator('summary').click()
        self.page.click('#openOtaBtn')
        self.page.wait_for_url('**/ota.html')
        self.assertEqual(self.page.evaluate("sessionStorage.getItem('mockGattDisconnected')"), 'yes')

    def test_layout_and_mobile(self):
        self.assertFalse(self.page.locator('#connectBtn').is_disabled())
        self.assertTrue(self.page.locator('#disconnectBtn').is_disabled())
        self.page.screenshot(path=str(ROOT / 'build/web-test/desktop.png'), full_page=True)
        self.page.set_viewport_size({'width': 390, 'height': 844})
        self.page.wait_for_timeout(200)
        self.assertLessEqual(self.page.evaluate('document.documentElement.scrollWidth'), 390)
        self.page.screenshot(path=str(ROOT / 'build/web-test/mobile.png'), full_page=True)
        self.connect()
        self.page.evaluate("document.querySelectorAll('details').forEach(el => el.open = true)")
        self.assertLessEqual(self.page.evaluate('document.documentElement.scrollWidth'), 390)
        self.page.screenshot(path=str(ROOT / 'build/web-test/mobile-expanded.png'), full_page=True)

    def test_data_uart_download_and_reconnect(self):
        self.connect()
        self.assertEqual(self.page.locator('#pagesValue').inner_text(), '45')
        self.assertEqual(self.page.locator('#resetValue').inner_text(), '已释放')
        raw = '你好 D1s\r\n<img src=x onerror=alert(1)>'.encode()
        self.page.evaluate('(b) => { bleMock.emit(3,b.slice(0,2)); bleMock.emit(3,b.slice(2)); bleMock.emit(5,[66,77,67,13,10]); }', list(raw))
        self.page.wait_for_function("document.getElementById('appBytes').textContent !== '0 B'")
        self.assertEqual(self.page.locator('img[src=x]').count(), 0)
        command = 'echo ' + '中文' * 25
        self.page.fill('#commandInput', command)
        self.page.click('#sendBtn')
        self.page.wait_for_function('bleMock.writes.flat().includes(13)')
        sent = bytes(self.page.evaluate('bleMock.writes.flat()'))
        self.assertEqual(sent, (command + '\r').encode())
        self.assertLessEqual(max(self.page.evaluate('bleMock.writes.map(x=>x.length)')), 20)
        self.page.click('[data-key="ctrl-c"]')
        self.page.wait_for_function('bleMock.writes.flat().at(-1) === 3')
        with self.page.expect_download() as download:
            self.page.click('[data-save="app"]')
        self.assertEqual(Path(download.value.path()).read_bytes(), raw)
        self.page.click('#refreshBtn')
        self.page.wait_for_timeout(250)
        self.assertEqual(self.page.evaluate('bleMock.maxActive'), 1)
        self.page.screenshot(path=str(ROOT / 'build/web-test/connected.png'), full_page=True)
        self.page.click('#disconnectBtn')
        self.page.wait_for_function("document.getElementById('connectionState').textContent === '未连接'")
        self.assertFalse(self.page.locator('[data-save="app"]').is_disabled())
        self.connect()
        before = self.page.locator('#appBytes').inner_text()
        self.page.evaluate('bleMock.oldChars[0][3].emit([88,88,88])')
        self.assertEqual(self.page.locator('#appBytes').inner_text(), before)

    def test_recovery_requires_explicit_action_and_reports_disconnect(self):
        self.connect()
        self.page.click('[data-recovery="rescue-download"]')
        self.assertTrue(self.page.locator('#recoveryDialog').is_visible())
        self.assertIn('xfel version', self.page.locator('#recoveryCommand').inner_text())
        self.assertNotIn('rescue-download', self.page.evaluate('bleMock.commands'))
        self.page.click('#recoveryConfirm')
        self.page.wait_for_function('bleMock.commands.includes("rescue-download")')
        self.page.wait_for_function("document.getElementById('connectionState').textContent === '未连接'")
        self.assertIn('确认', self.page.locator('#notice').inner_text())
        self.assertNotIn('恢复完成', self.page.locator('#notice').inner_text())

    def test_queued_operations_stop_after_disconnect(self):
        self.connect()
        self.page.evaluate("document.querySelector('[data-command=boot]').click(); document.querySelector('[data-command=reset]').click(); document.getElementById('disconnectBtn').click();")
        self.page.wait_for_timeout(250)
        self.assertNotIn('reset', self.page.evaluate('bleMock.commands'))
        self.assertEqual(self.page.locator('#connectionState').inner_text(), '未连接')

    def test_unsupported_browser(self):
        self.page.add_init_script("Object.defineProperty(navigator,'bluetooth',{configurable:true,value:undefined});")
        self.page.reload(wait_until='networkidle')
        self.assertTrue(self.page.locator('#capabilityNotice').is_visible())
        self.assertTrue(self.page.locator('#connectBtn').is_disabled())

if __name__ == '__main__':
    unittest.main()

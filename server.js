// AI Receptionist backend. No dependencies. Node 18+.
const http = require('http'), fs = require('fs'), path = require('path');
const PORT = process.env.PORT || 3000;
const SECRET = process.env.VAPI_SECRET || '';
const ADMIN = process.env.ADMIN_KEY || '';
const DBF = path.join(process.env.DATA_DIR || __dirname, 'data.json');
const BIZ = JSON.parse(fs.readFileSync(path.join(__dirname, 'businesses.json'), 'utf8'));
let db = { appointments: [], messages: [], calls: [] };
try { db = JSON.parse(fs.readFileSync(DBF, 'utf8')); } catch {}
const save = () => { const t = DBF + '.tmp'; fs.writeFileSync(t, JSON.stringify(db)); fs.renameSync(t, DBF); };
const log = (...a) => console.log(new Date().toISOString(), ...a);
const DAYS = ['sun','mon','tue','wed','thu','fri','sat'];
const toMin = t => { const [h, m] = t.split(':').map(Number); return h * 60 + m; };
const fmt = m => String(Math.floor(m / 60)).padStart(2, '0') + ':' + String(m % 60).padStart(2, '0');
const digits = p => String(p || '').replace(/\D/g, '').slice(-10);
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));

function nowIn(tz) {
  const p = new Intl.DateTimeFormat('en-CA', { timeZone: tz, year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', hour12: false }).formatToParts(new Date());
  const g = k => p.find(x => x.type === k).value;
  return { date: `${g('year')}-${g('month')}-${g('day')}`, min: (+g('hour') % 24) * 60 + +g('minute') };
}
function findService(b, name) {
  const n = String(name || '').toLowerCase();
  return b.services.find(s => s.name.toLowerCase() === n) || b.services.find(s => n && (s.name.toLowerCase().includes(n) || n.includes(s.name.toLowerCase())));
}
function slots(id, b, date, dur) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) return null;
  if ((b.closedDates || []).includes(date)) return [];
  const h = b.hours[DAYS[new Date(date + 'T12:00:00Z').getUTCDay()]];
  if (!h) return [];
  const now = nowIn(b.timezone), out = [];
  const booked = db.appointments.filter(a => a.biz === id && a.date === date && a.status === 'booked');
  for (let s = toMin(h[0]); s + dur <= toMin(h[1]); s += 30) {
    if (date < now.date || (date === now.date && s <= now.min + 30)) continue;
    const overlap = booked.filter(a => toMin(a.time) < s + dur && s < toMin(a.time) + a.minutes).length;
    if (overlap < (b.staff || 1)) out.push(fmt(s));
  }
  return out;
}

const tools = {
  check_availability(id, b, a) {
    const svc = findService(b, a.service);
    if (!svc) return `Unknown service. Offer one of: ${b.services.map(s => s.name).join(', ')}.`;
    const s = slots(id, b, a.date, svc.minutes);
    if (s === null) return 'Invalid date. Use YYYY-MM-DD.';
    if (!s.length) return `No openings on ${a.date}. Offer another day.`;
    return `Open start times on ${a.date} for ${svc.name} (${svc.minutes} min): ${s.slice(0, 8).join(', ')} (24-hour clock).`;
  },
  book_appointment(id, b, a) {
    const svc = findService(b, a.service);
    if (!svc) return `Unknown service. Offer one of: ${b.services.map(s => s.name).join(', ')}.`;
    if (!a.name || digits(a.phone).length < 10) return 'Need the customer name and a 10-digit phone number first.';
    const dup = db.appointments.find(x => x.biz === id && x.status === 'booked' && x.date === a.date && x.time === a.time && digits(x.phone) === digits(a.phone));
    if (dup) return `Already booked: ${dup.service} on ${dup.date} at ${dup.time}.`;
    const free = slots(id, b, a.date, svc.minutes);
    if (!free || !free.includes(a.time)) return 'That time is not available. Call check_availability again and offer another time.';
    const appt = { id: Date.now().toString(36), biz: id, name: a.name, phone: digits(a.phone), email: a.email || '', service: svc.name,
      minutes: svc.minutes, date: a.date, time: a.time, status: 'booked', created: new Date().toISOString() };
    db.appointments.push(appt); save(); log('BOOKED', id, appt.id);
    return `Booked ${svc.name} for ${a.name} on ${a.date} at ${a.time}. Confirmation id ${appt.id}.`;
  },
  cancel_appointment(id, b, a) {
    const x = db.appointments.find(x => x.biz === id && x.status === 'booked' && x.date === a.date && x.time === a.time && digits(x.phone) === digits(a.phone));
    if (!x) return 'No matching appointment found. Ask the caller to confirm the phone number, date and time.';
    x.status = 'cancelled'; save(); log('CANCELLED', id, x.id);
    return `Cancelled ${x.service} on ${x.date} at ${x.time}.`;
  },
  take_message(id, b, a) {
    db.messages.push({ biz: id, name: a.name || '', phone: digits(a.phone), message: a.message || '', created: new Date().toISOString() });
    save(); log('MESSAGE', id); return 'Message saved. The team will call back.';
  }
};

function handleVapi(id, b, msg) {
  if (msg.type === 'tool-calls') {
    const list = msg.toolCallList || msg.toolWithToolCallList?.map(t => t.toolCall) || [];
    return { results: list.map(tc => {
      const name = tc.name || tc.function?.name;
      let args = tc.arguments ?? tc.function?.arguments ?? {};
      if (typeof args === 'string') { try { args = JSON.parse(args); } catch { args = {}; } }
      let result;
      try { result = tools[name] ? tools[name](id, b, args) : 'Unknown tool.'; }
      catch (e) { log('TOOL ERROR', name, e.message); result = 'System error. Apologize and offer to take a message instead.'; }
      return { toolCallId: tc.id, result };
    }) };
  }
  if (msg.type === 'end-of-call-report') {
    db.calls.push({ biz: id, from: msg.call?.customer?.number || '', summary: msg.summary || msg.analysis?.summary || '',
      transcript: msg.transcript || msg.artifact?.transcript || '', ended: msg.endedReason || '', created: new Date().toISOString() });
    save();
  }
  return {};
}

function adminPage(id) {
  const rows = (arr, cols) => arr.filter(x => x.biz === id).reverse().map(x => '<tr>' + cols.map(c => `<td>${esc(x[c])}</td>`).join('') + '</tr>').join('');
  const th = c => c.map(x => `<th>${x}</th>`).join('');
  const A = ['date','time','name','phone','service','status'], M = ['created','name','phone','message'], C = ['created','from','summary'];
  return `<!doctype html><meta name=viewport content="width=device-width,initial-scale=1"><style>body{font:14px system-ui;margin:12px}table{border-collapse:collapse;display:block;overflow-x:auto;margin-bottom:24px}td,th{border:1px solid #ccc;padding:4px 8px;text-align:left}</style>
<h2>${esc(BIZ[id].name)}</h2><h3>Appointments</h3><table><tr>${th(A)}</tr>${rows(db.appointments, A)}</table>
<h3>Messages</h3><table><tr>${th(M)}</tr>${rows(db.messages, M)}</table><h3>Calls</h3><table><tr>${th(C)}</tr>${rows(db.calls, C)}</table>`;
}

http.createServer((req, res) => {
  const u = new URL(req.url, 'http://x');
  const send = (code, body, type = 'application/json') => { res.writeHead(code, { 'Content-Type': type }); res.end(typeof body === 'string' ? body : JSON.stringify(body)); };
  if (req.method === 'GET' && u.pathname === '/') return send(200, 'AI receptionist running', 'text/plain');
  const id = u.searchParams.get('biz');
  if (req.method === 'GET' && u.pathname === '/admin') {
    if (!ADMIN || u.searchParams.get('key') !== ADMIN) return send(401, 'Unauthorized', 'text/plain');
    return BIZ[id] ? send(200, adminPage(id), 'text/html') : send(404, 'Unknown biz', 'text/plain');
  }
  if (req.method === 'POST' && u.pathname === '/vapi') {
    if (SECRET && req.headers['x-vapi-secret'] !== SECRET) return send(401, { error: 'bad secret' });
    if (!BIZ[id]) return send(404, { error: 'unknown business' });
    let raw = ''; req.on('data', c => { raw += c; if (raw.length > 2e6) req.destroy(); });
    req.on('end', () => {
      try { send(200, handleVapi(id, BIZ[id], JSON.parse(raw).message || {})); }
      catch (e) { log('ERROR', e.message); send(200, { results: [] }); }
    });
    return;
  }
  send(404, { error: 'not found' });
}).listen(PORT, () => log('listening on', PORT));

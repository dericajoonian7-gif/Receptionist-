// Creates a Vapi assistant for one business. Usage: node create-assistant.js demo-barber
const BIZ = require('./businesses.json');
const id = process.argv[2], b = BIZ[id];
const { VAPI_API_KEY, PUBLIC_URL, VAPI_SECRET = '' } = process.env;
if (!b || !VAPI_API_KEY || !PUBLIC_URL) { console.error('Usage: VAPI_API_KEY=.. PUBLIC_URL=https://your-app.onrender.com node create-assistant.js <business-id>'); process.exit(1); }

const hours = Object.entries(b.hours).map(([d, h]) => `${d}: ${h ? h.join('-') : 'closed'}`).join(', ');
const system = `You are the phone receptionist for ${b.name} at ${b.address}. Today is {{"now" | date: "%A %Y-%m-%d", "${b.timezone}"}}.
Be warm, brief and natural: one or two sentences at a time, one question at a time. Say "um" or "let me check" rarely.
HOURS: ${hours}. Closed on: ${(b.closedDates || []).join(', ') || 'none'}.
SERVICES: ${b.services.map(s => `${s.name} (${s.minutes} min, ${s.price})`).join('; ')}.
FAQ: ${b.faqs.map(f => `Q: ${f.q} A: ${f.a}`).join(' ')}
POLICIES: ${b.policies}
OWNER NOTES: ${b.instructions}
RULES:
- Only use the information above. If you don't know, say so and offer to take a message with take_message. Never guess prices, make promises, give discounts or refunds.
- To book: learn the service and preferred day, call check_availability, offer 2-3 times, then collect full name and phone number (read the number back to confirm), then call book_appointment. Only say it is booked after the tool confirms. Dates are YYYY-MM-DD, times are 24-hour HH:MM when calling tools.
- To cancel: get phone, date and time, call cancel_appointment.
- Complaints: apologize, stay calm, take a message, never argue or admit liability.
- Medical, legal, or emergency questions: do not give advice; for emergencies tell them to hang up and call 911.
- If the caller asks for a human, transfer the call if possible, otherwise take a message.
- If a tool fails, apologize and take a message instead.`;

const fn = (name, description, properties, required) => ({
  type: 'function', async: false,
  function: { name, description, parameters: { type: 'object', properties, required } },
  server: { url: `${PUBLIC_URL}/vapi?biz=${id}`, secret: VAPI_SECRET },
  messages: [{ type: 'request-start', content: 'One moment.' }]
});
const S = d => ({ type: 'string', description: d });
const toolsList = [
  fn('check_availability', 'Get open appointment start times for a service on a date.', { service: S('Service name'), date: S('YYYY-MM-DD') }, ['service', 'date']),
  fn('book_appointment', 'Book an appointment after availability was checked.', { name: S('Customer full name'), phone: S('10-digit phone'), email: S('Optional email'), service: S('Service name'), date: S('YYYY-MM-DD'), time: S('HH:MM 24-hour') }, ['name', 'phone', 'service', 'date', 'time']),
  fn('cancel_appointment', 'Cancel an existing appointment.', { phone: S('10-digit phone'), date: S('YYYY-MM-DD'), time: S('HH:MM 24-hour') }, ['phone', 'date', 'time']),
  fn('take_message', 'Save a message for the business team.', { name: S('Caller name'), phone: S('Callback number'), message: S('The message') }, ['message'])
];
if (b.transferNumber) toolsList.push({ type: 'transferCall', destinations: [{ type: 'number', number: b.transferNumber, message: 'Connecting you to a team member.' }] });

const body = {
  name: `${b.name} Receptionist`,
  firstMessage: `Thanks for calling ${b.name}, how can I help you?`,
  model: { provider: 'openai', model: 'gpt-4o-mini', temperature: 0.4, messages: [{ role: 'system', content: system }], tools: toolsList },
  voice: { provider: 'vapi', voiceId: 'Elliot' },
  transcriber: { provider: 'deepgram', model: 'nova-2', language: 'en' },
  server: { url: `${PUBLIC_URL}/vapi?biz=${id}`, secret: VAPI_SECRET },
  serverMessages: ['end-of-call-report'],
  maxDurationSeconds: 600, silenceTimeoutSeconds: 30, backgroundDenoisingEnabled: true
};
fetch('https://api.vapi.ai/assistant', { method: 'POST', headers: { Authorization: `Bearer ${VAPI_API_KEY}`, 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
  .then(async r => { const j = await r.json(); console.log(r.ok ? `Created assistant: ${j.id}` : `Error ${r.status}: ${JSON.stringify(j)}`); });

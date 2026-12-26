// Supplied platform slice: one process, five modules, clear borders. Modules talk through the small
// functions below ("ports"). What stands behind the model port is chosen in settings.json ("adapters").
import http from 'node:http';
import fs from 'node:fs';

const read = (file) => JSON.parse(fs.readFileSync(file, 'utf8'));
const settings = read('settings.json');
const active = fs.existsSync('out/adapter.txt') ? fs.readFileSync('out/adapter.txt', 'utf8').trim() : settings.model_adapter;

// Audit module: append only, one line for each step, always with the full chain of who acted for whom.
const audit = (context, step, detail) =>
  fs.appendFileSync('out/audit.jsonl', JSON.stringify({ request_id: context.id, adapter: active, chain: context.chain.join(' > '), step, detail: String(detail) }) + '\n');

// Policy module: asks OPA. No answer means no access.
async function policy(user) {
  try {
    const reply = await fetch('http://opa:8181/v1/data/access/decision', { method: 'POST', body: JSON.stringify({ input: { user } }) });
    return (await reply.json()).result ?? { allow: false };
  } catch { return { allow: false }; }
}

// Retrieval module: shared words of five letters or more, only within the documents the policy allows.
const words = (text) => new Set(text.toLowerCase().match(/[a-z]{5,}/g) ?? []);
function retrieve(question, access) {
  const asked = words(question);
  return read('documents.json').documents
    .filter((d) => d.tenant === access.tenant && access.levels.includes(d.level))
    .map((d) => ({ ...d, score: [...words(d.text)].filter((w) => asked.has(w)).length }))
    .filter((d) => d.score > 0).sort((a, b) => b.score - a.score || a.id.localeCompare(b.id)).slice(0, 2);
}

// Model module: two providers with different formats. Each adapter returns { answer, input_tokens }.
const post = async (path, body) => { const r = await fetch(`http://mock:3000/${path}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }); if (!r.ok) throw new Error('provider error'); return r.json(); };
const adapters = {
  alpha: async (prompt, source) => { const r = await post('alpha/chat', { source, messages: [{ role: 'user', content: prompt }] }); return { answer: r.choices[0].message.content, input_tokens: r.usage.prompt_tokens }; },
  beta: async (prompt, source) => { const r = await post('beta/generate', { source, input: prompt }); return { answer: r.output.text, input_tokens: r.tokens.in }; },
};

let count = 0;
http.createServer((request, response) => {
  let body = '';
  request.on('data', (chunk) => (body += chunk));
  request.on('end', async () => {
    if (request.url === '/ready') return response.end('ok');
    const user = request.headers['x-demo-user'] ?? 'nobody';
    const context = { id: `${active}-${String(++count).padStart(2, '0')}`, chain: [user, 'assistant-api'] };
    const send = (status, value) => {
      audit(context, 'response', status);
      response.statusCode = status;
      response.setHeader('Content-Type', 'application/json');
      response.end(JSON.stringify({ request_id: context.id, ...value }));
    };
    audit(context, 'request', `${request.method} ${request.url}`);
    let question;
    try { ({ question } = JSON.parse(body)); } catch { /* handled below */ }
    if (typeof question !== 'string' || question.length < 3) return send(400, { error: 'question is missing or too short' });
    const access = await policy(user);
    audit(context, 'policy', access.allow ? 'allow' : 'deny');
    if (!access.allow) return send(403, { error: 'not allowed' });
    const found = retrieve(question, access);
    context.chain.push('retrieval');
    audit(context, 'retrieval', found.map((d) => d.id).join(' ') || 'nothing');
    if (!found.length) return send(200, { answer: 'I found nothing about this in the documents you may read.', citations: [], model: 'none' });
    try {
      context.chain.push(`model:${active}`);
      const reply = await adapters[active](`Answer from the source only. Source: ${found[0].text} Question: ${question}`, found[0].text);
      audit(context, 'model', `${reply.input_tokens} input tokens`);
      return send(200, { answer: reply.answer, citations: [found[0].id], model: active, input_tokens: reply.input_tokens });
    } catch { return send(502, { error: 'no model answered' }); }
  });
}).listen(3000);

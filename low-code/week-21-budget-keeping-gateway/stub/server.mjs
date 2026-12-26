// Supplied gateway. Every rule is one numbered step, and every decision is written to a ledger on disk.
import http from 'node:http';
import crypto from 'node:crypto';
import fs from 'node:fs';
import { DatabaseSync } from 'node:sqlite';

const s = JSON.parse(fs.readFileSync('gateway.json', 'utf8'));
const db = new DatabaseSync('out/ledger.db');
db.exec(`CREATE TABLE IF NOT EXISTS ledger (n INTEGER PRIMARY KEY, id TEXT, tenant TEXT, state TEXT, reserved INT, charged INT);
  CREATE TABLE IF NOT EXISTS answers (tenant TEXT, idem TEXT, body TEXT, reply TEXT, PRIMARY KEY (tenant, idem));
  CREATE TABLE IF NOT EXISTS cache (scope TEXT, prompt TEXT, until INT, answer TEXT, PRIMARY KEY (scope, prompt))`);
// After a crash nobody knows whether the provider did the work, so the full reservation stays charged.
db.exec("UPDATE ledger SET state = 'lost', charged = reserved WHERE state = 'reserved'");

const buckets = {}, breaker = { failures: 0, open_until: 0 };
const spent = (tenant) => db.prepare("SELECT coalesce(sum(CASE state WHEN 'reserved' THEN reserved ELSE charged END), 0) AS x FROM ledger WHERE tenant = ?").get(tenant).x;
const price = (route, input, output) => input * s.prices[route].input + output * s.prices[route].output;

async function call(route, q) {
  try {
    const reply = await fetch(`http://mock:3000/${route}`, {
      method: 'POST', signal: AbortSignal.timeout(s.provider_timeout_ms),
      headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ prompt: q.prompt, lab_fault: route === 'primary' ? q.lab_fault : '' }),
    });
    return reply.ok ? await reply.json() : null;
  } catch { return null; }
}

async function handle(q) {
  const done = (status, extra) => ({ status, tried: '', charged: 0, answer: '', ...extra });
  // 1. Who is calling?
  const tenant = Object.keys(s.tenants).find((t) => s.tenants[t].demo_key === q.key);
  if (!tenant) return done(401, { note: 'unknown key' });
  const limits = s.tenants[tenant], now = q.time_ms;
  // 2. Seen this request before? Same key and same body: same answer, no charge.
  const body = crypto.createHash('sha256').update(JSON.stringify([q.prompt, q.max_tokens])).digest('hex');
  const seen = db.prepare('SELECT body, reply FROM answers WHERE tenant = ? AND idem = ?').get(tenant, q.idem);
  if (seen) return seen.body === body ? { ...JSON.parse(seen.reply), charged: 0, note: 'replayed' } : done(409, { note: 'key reused for a different request' });
  // 3. Answered recently for this tenant?
  const scope = s.cache_scope === 'tenant' ? tenant : 'everyone';
  const hit = db.prepare('SELECT answer FROM cache WHERE scope = ? AND prompt = ? AND until > ?').get(scope, q.prompt, now);
  if (hit) return done(200, { answer: hit.answer, note: 'cache' });
  // 4. Too fast? Each tenant has its own bucket that refills over time.
  const bucket = (buckets[tenant] ??= { tokens: limits.burst, at: now });
  bucket.tokens = Math.min(limits.burst, bucket.tokens + ((now - bucket.at) / 1000) * limits.refill_per_second);
  bucket.at = now;
  if (bucket.tokens < 1) return done(429, { note: 'rate limit' });
  bucket.tokens -= 1;
  // 5. Reserve the most this request could cost, before calling anyone.
  const most = Math.max(...Object.keys(s.prices).map((route) => price(route, q.prompt.length, q.max_tokens)));
  if (spent(tenant) + most > limits.budget) return done(402, { note: 'budget' });
  const row = db.prepare("INSERT INTO ledger (id, tenant, state, reserved, charged) VALUES (?, ?, 'reserved', ?, 0)").run(q.id, tenant, most).lastInsertRowid;
  // 6. Try the primary unless its breaker is open, then the fallback.
  const tried = [];
  let reply = null, route = '';
  if (now >= breaker.open_until) {
    tried.push('primary');
    reply = await call('primary', q);
    if (reply) { route = 'primary'; breaker.failures = 0; }
    else if (++breaker.failures >= s.breaker.failures) breaker.open_until = now + s.breaker.open_ms; // one trial call after that
  }
  if (!reply) { tried.push('fallback'); reply = await call('fallback', q); route = 'fallback'; }
  if (q.lab_fault === 'crash') process.exit(1); // the lab's power cut: after the provider, before the ledger
  // 7. Settle: charge what was used and give back the rest.
  const charged = reply ? price(route, reply.input_tokens, reply.output_tokens) : 0;
  db.prepare("UPDATE ledger SET state = ?, charged = ? WHERE n = ?").run(reply ? 'settled' : 'released', charged, row);
  if (!reply) return done(503, { tried: tried.join(' '), note: 'no provider' });
  const result = done(200, { answer: reply.answer, tried: tried.join(' '), charged, note: route });
  db.prepare('INSERT INTO answers VALUES (?, ?, ?, ?)').run(tenant, q.idem, body, JSON.stringify(result));
  db.prepare('INSERT OR REPLACE INTO cache VALUES (?, ?, ?, ?)').run(scope, q.prompt, now + s.cache_ms, reply.answer);
  return result;
}

http.createServer((request, response) => {
  let text = '';
  request.on('data', (chunk) => (text += chunk));
  request.on('end', async () => {
    if (request.url === '/ledger') return response.end(JSON.stringify(db.prepare('SELECT * FROM ledger ORDER BY n').all()));
    if (request.url === '/ready') return response.end('ok');
    const result = await handle(JSON.parse(text));
    response.statusCode = result.status;
    response.setHeader('Content-Type', 'application/json');
    response.end(JSON.stringify(result));
  });
}).listen(3000);

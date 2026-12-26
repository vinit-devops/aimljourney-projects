// Supplied client: sends fixtures/<part>.csv one request at a time and appends the replies to out/replies.csv.
import fs from 'node:fs';

const [part] = process.argv.slice(2);
const tenants = JSON.parse(fs.readFileSync('gateway.json', 'utf8')).tenants;
const [head, ...lines] = fs.readFileSync(`fixtures/${part}.csv`, 'utf8').trim().split('\n');
const columns = head.split(',');
for (let i = 0; ; i++) { // wait until the gateway answers
  try { await fetch('http://stub:3000/ready'); break; } catch (error) { if (i > 50) throw error; await new Promise((r) => setTimeout(r, 100)); }
}
const out = 'out/replies.csv';
if (!fs.existsSync(out)) fs.writeFileSync(out, 'id,step,tenant,time_ms,status,tried,charged,answer,note\n');
for (const line of lines) {
  const q = Object.fromEntries(line.split(',').map((v, i) => [columns[i], v]));
  let r;
  try {
    const reply = await fetch('http://stub:3000/chat', { method: 'POST', body: JSON.stringify({ ...q, key: tenants[q.tenant]?.demo_key ?? 'wrong', time_ms: Number(q.time_ms), max_tokens: Number(q.max_tokens) }) });
    r = await reply.json();
  } catch { r = { status: 0, tried: '', charged: 0, answer: '', note: 'connection lost' }; }
  fs.appendFileSync(out, [q.id, q.step, q.tenant, q.time_ms, r.status, r.tried, r.charged, r.answer, r.note].join(',') + '\n');
}
if (part === 'after-restart') fs.writeFileSync('out/ledger.json', await (await fetch('http://stub:3000/ledger')).text());

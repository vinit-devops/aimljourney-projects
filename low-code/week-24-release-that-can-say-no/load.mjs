// Supplied load test: a fixed number of requests, a fixed number at a time, measured from the caller's side.
import fs from 'node:fs';

const { requests, at_once } = JSON.parse(fs.readFileSync('settings.json', 'utf8')).load;
for (let i = 0; ; i++) { try { await fetch('http://stub:3000/'); break; } catch (error) { if (i > 50) throw error; await new Promise((r) => setTimeout(r, 100)); } }
let sent = 0;
const rows = [];
await Promise.all(Array.from({ length: at_once }, async () => {
  while (sent < requests) {
    const id = ++sent, start = performance.now();
    let status = 0;
    try { const reply = await fetch('http://stub:3000/'); await reply.text(); status = reply.status; } catch { /* status 0 means no answer */ }
    rows.push(`${id},${status},${(performance.now() - start).toFixed(1)}`);
  }
}));
fs.writeFileSync('out/load.csv', ['request,status,ms', ...rows, ''].join('\n'));

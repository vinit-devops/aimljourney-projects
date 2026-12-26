// Sends the load in settings.json to every variant and writes what it saw. Learners change settings.
import fs from 'node:fs';
import http from 'node:http';
import { setTimeout as sleep } from 'node:timers/promises';

const { load, reply, variants } = JSON.parse(fs.readFileSync('settings.json'));
const agent = new http.Agent({ maxSockets: Infinity });
const rows = ['variant,request,planned_ms,started_ms,first_token_ms,last_token_ms,left_early'];
const counted = ['variant,bytes_copied,tokens_made,tokens_after_leaving,finished,left'];

function ask(variant, n, planned, zero) {
  const leaves = load.leave_early_every > 0 && n % load.leave_early_every === 0;
  const started = performance.now() - zero;
  return new Promise((done) => {
    let first = 0, bytes = 0;
    const end = () => {
      rows.push([variant, n, planned, ...[started, first, performance.now() - zero].map((x) => x.toFixed(1)), leaves].join());
      done();
    };
    const req = http.get({ host: 'stub', port: 3000, path: '/', agent }, (res) => {
      res.on('data', (part) => {
        first ||= performance.now() - zero;
        bytes += part.length;
        if (leaves && bytes >= load.leave_after_tokens * reply.bytes_per_token) { req.destroy(); end(); }
      });
      res.on('end', end);
    });
    req.on('error', () => {});
  });
}

for (const v of variants) {
  await fetch('http://stub:3000/variant', { method: 'POST', body: JSON.stringify({ ...v, reply }) });
  const zero = performance.now(), open = [];
  for (let n = 1; n <= load.requests; n++) {
    const planned = (n - 1) * load.every_ms;
    if (load.mode === 'open') { // users don't wait for each other
      await sleep(Math.max(0, zero + planned - performance.now()));
      open.push(ask(v.name, n, planned, zero));
    } else await ask(v.name, n, planned, zero); // one after the other: a slow server slows its own test
  }
  await Promise.all(open);
  await sleep(reply.tokens * reply.ms_per_token * 2); // let abandoned work show itself
  const c = await (await fetch('http://stub:3000/counts')).json();
  counted.push([v.name, c.bytes_copied, c.tokens_made, c.tokens_after_leaving, c.finished, c.left].join());
}
fs.writeFileSync('out/requests.csv', rows.join('\n') + '\n');
fs.writeFileSync('out/counts.csv', counted.join('\n') + '\n');
process.exit(0);

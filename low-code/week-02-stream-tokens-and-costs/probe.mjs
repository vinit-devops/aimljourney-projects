// Measures the pretend model server the way a user would feel it. You change settings.json only.
import { readFileSync, writeFileSync } from 'node:fs';
import { setTimeout as sleep } from 'node:timers/promises';

const set = JSON.parse(readFileSync('settings.json', 'utf8')).probe;
const base = 'http://stub:3000';
const rows = [];

async function ask(name, id, options = {}) {
  const row = { case: name, id, status: 0, first_byte_ms: '', first_token_ms: '', total_ms: 0, tokens: 0, complete: false, ended: '' };
  const abort = new AbortController();
  const began = performance.now();
  const ms = () => Math.round(performance.now() - began);
  let silence;
  const listen = () => {
    clearTimeout(silence);
    silence = setTimeout(() => { row.ended = 'silent too long'; abort.abort(); }, set.give_up_after_silence_ms + (options.read_ms ?? 0));
  };
  try {
    const { read_ms, leave_after, ...body } = options;
    const res = await fetch(base, { method: 'POST', signal: abort.signal, body: JSON.stringify({ id, tokens: set.tokens_per_answer, ...body }) });
    row.status = res.status;
    if (res.status !== 200) { await res.text(); row.ended = 'turned away'; return; }
    let rest = '';
    const text = new TextDecoder();
    if (!options.queued) listen();
    for await (const part of res.body) {
      if (row.first_byte_ms === '') row.first_byte_ms = ms();
      if (!options.queued) listen();
      rest += text.decode(part, { stream: true });
      const lines = rest.split('\n');
      rest = lines.pop();
      for (const line of lines) {
        const event = JSON.parse(line);
        if (event.type === 'token') {
          if (row.first_token_ms === '') row.first_token_ms = ms();
          row.tokens++;
        }
        if (event.type === 'done') { row.complete = true; row.ended = 'finished'; } // only the server's own end marker counts
      }
      if (leave_after && row.tokens >= leave_after) { row.ended = 'user left'; abort.abort(); }
      if (read_ms) await sleep(read_ms);
    }
  } catch (problem) {
    if (problem.name !== 'AbortError') throw problem;
  } finally {
    clearTimeout(silence);
    row.total_ms = ms();
    rows.push(row);
  }
}

for (let n = 1; n <= set.normal_runs; n++) await ask('normal', `normal-${n}`);
await ask('user leaves', 'leaves', { leave_after: set.user_leaves_after_tokens });
await ask('stream stalls', 'stalls', { stall_after: 3 });
await ask('slow reader', 'slow', { pad: 800_000, tokens: 15, read_ms: 15 });
await sleep(700); // give the server time to show whether it kept working for nobody
await Promise.all(Array.from({ length: set.burst }, (_, n) => ask('burst', `burst-${n + 1}`, { queued: true })));

const stats = await (await fetch(`${base}/stats`)).json();
const csv = (list) => [Object.keys(list[0]).join(','), ...list.map((r) => Object.values(r).join(','))].join('\n') + '\n';
writeFileSync('out/timings.csv', csv(rows));
writeFileSync('out/server_streams.csv', csv(Object.entries(stats.streams).map(([id, s]) => ({ id, ...s }))));
writeFileSync('out/server.csv', csv([{ max_active: stats.max_active, rejected: stats.rejected }]));

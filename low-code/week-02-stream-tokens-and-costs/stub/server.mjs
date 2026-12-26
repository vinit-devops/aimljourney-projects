// A pretend model server. It streams made-up tokens, but its slots, queue, cancellation and
// backpressure are real. You change settings.json, not this file.
import http from 'node:http';
import { readFileSync } from 'node:fs';

const set = JSON.parse(readFileSync('settings.json', 'utf8')).server;
const sleep = (ms) => new Promise((done) => setTimeout(done, ms));
const waiting = [];
const stats = { active: 0, max_active: 0, rejected: 0, streams: {} };

async function takeSlot() {
  if (stats.active >= set.slots) await new Promise((go) => waiting.push(go));
  else stats.active++;
  stats.max_active = Math.max(stats.max_active, stats.active);
}
function freeSlot() {
  const next = waiting.shift();
  if (next) next(); // hand the slot straight to the next request
  else stats.active--;
}

async function generate(ask, res) {
  const seen = (stats.streams[ask.id] = { generated: 0, after_client_left: 0, max_buffered: 0 });
  let gone = false;
  let leave;
  const left = new Promise((done) => (leave = done));
  res.on('close', () => { gone = !res.writableFinished; leave(); });
  const send = (event) => res.write(JSON.stringify(event) + '\n');
  res.writeHead(200, { 'content-type': 'application/x-ndjson' });
  send({ type: 'start', id: ask.id }); // the first byte: nothing useful yet
  await takeSlot();
  try {
    await sleep(set.first_token_ms);
    for (let n = 1; n <= ask.tokens; n++) {
      if (gone && set.stop_when_client_leaves) return;
      if (ask.stall_after && n > ask.stall_after) {
        await (set.stop_when_client_leaves ? Promise.race([left, sleep(60000)]) : sleep(60000));
        return;
      }
      const room = send({ type: 'token', n, text: 'word ' + 'x'.repeat(ask.pad ?? 0) });
      seen.generated++;
      if (gone) seen.after_client_left++;
      seen.max_buffered = Math.max(seen.max_buffered, res.writableLength);
      if (!room && set.wait_for_slow_readers && !gone) {
        await Promise.race([new Promise((done) => res.once('drain', done)), left]);
      }
      await sleep(set.token_ms);
    }
    send({ type: 'done', output_tokens: ask.tokens });
    res.end();
  } finally {
    freeSlot();
  }
}

http.createServer(async (req, res) => {
  if (req.url === '/stats') return res.end(JSON.stringify(stats));
  let body = '';
  for await (const part of req) body += part;
  if (stats.active >= set.slots && waiting.length >= set.queue) {
    stats.rejected++;
    return res.writeHead(429).end('{"error":"queue is full"}');
  }
  await generate(JSON.parse(body), res);
}).listen(3000);

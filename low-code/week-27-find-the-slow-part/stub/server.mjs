// A small streaming server with three habits that settings.json can switch: how it prepares a
// request, how it buffers the reply, and what it does when the user leaves. Learners change settings.
import http from 'node:http';
import { setTimeout as sleep } from 'node:timers/promises';

let now = {}, counts = {};
const reset = (v) => { now = v; counts = { bytes_copied: 0, tokens_made: 0, tokens_after_leaving: 0, finished: 0, left: 0 }; };
const PREPARE_MS = 30;

http.createServer(async (req, res) => {
  if (req.url === '/variant') {
    let body = '';
    for await (const part of req) body += part;
    reset(JSON.parse(body));
    return res.end();
  }
  if (req.url === '/counts') return res.end(JSON.stringify(counts));

  let gone = false;
  res.on('close', () => { if (!res.writableFinished) { gone = true; counts.left++; } });
  if (now.prepare === 'blocks everyone') { // busy work: nothing else can run in this process
    const end = performance.now() + PREPARE_MS;
    while (performance.now() < end);
  } else await sleep(PREPARE_MS); // the same wait, but other requests continue

  let sofar = Buffer.alloc(0);
  for (let i = 0; i < now.reply.tokens; i++) {
    if (gone && now.when_user_leaves === 'stops') return;
    await sleep(now.reply.ms_per_token);
    counts.tokens_made++;
    if (gone) counts.tokens_after_leaving++;
    const token = Buffer.alloc(now.reply.bytes_per_token, 'x');
    if (now.buffer === 'copies again') { // rebuild the whole reply for each token
      sofar = Buffer.concat([sofar, token]);
      counts.bytes_copied += sofar.length;
    } else counts.bytes_copied += token.length;
    if (!gone) res.write(token);
  }
  if (!gone) { counts.finished++; res.end(); }
}).listen(3000);

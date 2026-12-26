// Supplied simulator. One GPU, virtual time, no model. Each step produces one token for every running
// request, and also reads prompt tokens. The step takes:
//   step_base_ms + ms_per_running_request x running + ms_per_prompt_token x prompt tokens read
// Memory is paged: a request holds ceil((prompt + output so far) / block_tokens) blocks. When a running
// request needs a block and none is free, the newest one is stopped, loses its blocks and starts again.
import fs from 'node:fs';

const s = JSON.parse(fs.readFileSync('settings.json', 'utf8'));
const [head, ...lines] = fs.readFileSync('scenarios.csv', 'utf8').trim().split('\n');
const scenarios = lines.map((line) => Object.fromEntries(line.split(',').map((v, i) => [head.split(',')[i], v])));

function requests(c) { // the same mix every time: mostly short answers, every fifth one long
  return Array.from({ length: s.requests }, (_, i) => ({
    id: i + 1, arrival: i * Number(c.arrive_every_ms),
    prompt: c.long_prompts === 'yes' && i % 10 === 9 ? 2400 : 80 + ((i * 53) % 160),
    output: i % 5 === 4 ? 160 : 20 + ((i * 17) % 30),
    read: 0, made: 0, first: null, last: null, gap: 0, restarts: 0, wasted: 0,
  }));
}
const blocks = (r) => Math.ceil((r.prompt + r.made + 1) / s.block_tokens);

function simulate(c) {
  const all = requests(c), total = Number(c.blocks), chunk = Number(c.chunk_tokens) || Infinity;
  let now = 0, busy = 0, waiting = [...all], running = [];
  const free = () => total - running.reduce((sum, r) => sum + blocks(r), 0);
  while (waiting.length || running.length) {
    // Admission. Static batching waits until the whole batch is finished. Continuous fills any free slot.
    if (c.batching === 'continuous' || running.length === 0) {
      while (running.length < s.slots && waiting[0]?.arrival <= now && blocks(waiting[0]) <= free()) running.push(waiting.shift());
    }
    if (!running.length) { now = Math.max(now, waiting[0].arrival); continue; }
    // Paging. Stop the newest request until everyone left can grow by one token.
    while (free() < 0 && running.length > 1) {
      const victim = running.pop();
      victim.wasted += victim.read + victim.made; victim.restarts++; victim.read = 0; victim.made = 0;
      waiting.unshift(victim);
    }
    let budget = chunk, read = 0;
    for (const r of running) {
      const take = Math.min(r.prompt - r.read, budget);
      r.read += take; budget -= take; read += take;
    }
    const active = running.filter((r) => r.made < r.output);
    const cost = s.step_base_ms + s.ms_per_running_request * active.length + s.ms_per_prompt_token * read;
    now += cost; busy += cost;
    for (const r of active) {
      if (r.read < r.prompt) continue; // the prompt is not finished, so there is no token yet
      r.made++;
      r.first ??= now;
      if (r.made > 1 && r.last !== null) r.gap = Math.max(r.gap, now - r.last);
      r.last = now;
      if (r.made === r.output) r.done = now;
    }
    // A static batch keeps finished requests in their slots until the longest one is done.
    if (c.batching === 'continuous') running = running.filter((r) => r.made < r.output);
    else if (running.every((r) => r.made === r.output)) running = [];
  }
  return all.map((r) => [c.scenario, r.id, r.arrival, r.prompt, r.output, r.first, r.done, r.gap, r.restarts, r.wasted, busy, now].map((v) => (typeof v === 'number' ? Math.round(v * 1000) / 1000 : v)).join(','));
}
const header = 'scenario,id,arrival,prompt,output,first,done,longest_gap,restarts,wasted_tokens,busy_ms,end_ms';
fs.writeFileSync('out/requests.csv', [header, ...scenarios.flatMap(simulate), ''].join('\n'));

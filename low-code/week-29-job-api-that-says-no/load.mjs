// Sends requests on a fixed schedule to one lane for each rate in settings.json.
import fs from 'node:fs';
import { setTimeout as sleep } from 'node:timers/promises';

const { load } = JSON.parse(fs.readFileSync('settings.json'));
const rows = ['requests_per_second,planned_ms,took_ms,status'], samples = ['requests_per_second,at_ms,in_system'];
const zero = performance.now(), end = load.seconds * 1000;
let sampling = true;
const sampler = (async () => {
  while (sampling) {
    const at = performance.now() - zero;
    const lanes = await (await fetch('http://stub:3000/lanes')).json();
    if (at <= end) for (const [lane, l] of Object.entries(lanes)) samples.push([lane, at.toFixed(0), l.waiting + l.busy].join());
    await sleep(10);
  }
})();
await Promise.all(load.requests_per_second.map(async (rate) => {
  const open = [];
  for (let n = 0; n < rate * load.seconds; n++) {
    const planned = (n * 1000) / rate;
    await sleep(Math.max(0, zero + planned - performance.now()));
    open.push(fetch('http://stub:3000/work', { method: 'POST', body: JSON.stringify({ lane: String(rate) }) }).then((r) =>
      rows.push([rate, planned.toFixed(0), (performance.now() - zero - planned).toFixed(1), r.status].join())));
  }
  await Promise.all(open);
}));
sampling = false;
await sampler;
fs.writeFileSync('out/load.csv', rows.join('\n') + '\n');
fs.writeFileSync('out/samples.csv', samples.join('\n') + '\n');

// Supplied simulator: one minute per step, no GPU. The same rush is served three times, each time scaled on a different signal.
import fs from 'node:fs';

const s = JSON.parse(fs.readFileSync('settings.json', 'utf8'));
const demand = fs.readFileSync('demand.csv', 'utf8').trim().split('\n').slice(1).map((l) => Number(l.split(',')[1]));
const rows = [];
for (const [signal, { target }] of Object.entries(s.signals)) {
  let ready = s.min_replicas, starting = [], queue = 0, quiet = 0;
  demand.forEach((arriving, minute) => {
    ready += starting.filter((at) => at === minute).length;
    starting = starting.filter((at) => at > minute);
    const lost = minute === s.spot_loss_minute ? Math.min(s.spot_replicas_lost, ready - 1) : 0;
    ready -= lost;
    const capacity = ready * s.requests_per_replica_minute;
    const served = Math.min(queue + arriving, capacity);
    const left = queue + arriving - served;
    const refused = Math.max(0, left - s.queue_limit); // a full queue turns people away
    queue = left - refused;
    // How many replicas does this signal ask for? The three rules are the point of the lab.
    const wanted = {
      'gpu use': Math.ceil((ready * (served / capacity)) / target), // never sees demand above 100%
      'waiting requests': queue > 0 ? Math.max(ready, Math.ceil(queue / target)) : Math.ceil(served / s.requests_per_replica_minute),
      'waiting and arriving': Math.ceil((arriving + queue / 5) / target),
    }[signal];
    const goal = Math.min(s.max_replicas, Math.max(s.min_replicas, wanted));
    const have = ready + starting.length;
    if (goal > have) { quiet = 0; for (let i = have; i < goal; i++) starting.push(minute + s.cold_start_minutes); }
    else if (goal < ready && !starting.length && ++quiet >= s.scale_down_after_minutes) { ready--; quiet = s.scale_down_after_minutes - 2; }
    else if (goal >= ready) quiet = 0;
    rows.push([signal, minute, arriving, served, refused, queue, ready + starting.length, ready, Math.round((100 * served) / capacity)].join(','));
  });
}
fs.writeFileSync('out/minutes.csv', ['signal,minute,arriving,served,refused,waiting,paid_replicas,ready_replicas,gpu_use_pct', ...rows, ''].join('\n'));

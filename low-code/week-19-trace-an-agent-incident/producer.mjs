// Supplied program: writes the producer's spans and messages as SQL. Time is virtual, so results repeat.
import crypto from 'node:crypto';
import fs from 'node:fs';

const s = JSON.parse(fs.readFileSync('settings.json', 'utf8'));
const id = (text, length) => crypto.createHash('sha256').update(text).digest('hex').slice(0, length);
const lines = [];
for (let n = 1; n <= s.tasks; n++) {
  const task = `T${String(n).padStart(3, '0')}`, trace = id(`trace ${task}`, 32), span = id(`send ${task}`, 16);
  const at = n * s.arrive_every_ms, fault = s.faults.find((f) => n >= f.from_task && n <= f.to_task) ?? {};
  lines.push(`INSERT INTO spans VALUES ('${span}', '${trace}', '', 'producer', 'send task', '${task}', ${at}, ${at + 20}, 'ok');`);
  for (let copy = 1; copy <= (fault.send_twice ? 2 : 1); copy++) {
    lines.push(`INSERT INTO jobs VALUES ('${task}-${copy}', '${task}', '00-${trace}-${span}-01', '${n} + ${n}', ${at + 20 * copy});`);
  }
}
fs.writeFileSync('out/producer.sql', lines.join('\n') + '\n');

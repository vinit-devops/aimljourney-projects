// The coding agent's long job: write each task to its own branch, and note every finished step in a journal.
// Usage: node worker.mjs [crash point] [task]. It continues after the last step that the journal can prove.
import { createHash } from 'node:crypto';
import { appendFileSync, existsSync, readFileSync, writeFileSync } from 'node:fs';

const [crashPoint, crashTask] = process.argv.slice(2);
const FILE = 'out/journal.jsonl';
const die = () => process.kill(process.pid, 'SIGKILL');
const seal = (previous, entry) => createHash('sha256').update(previous + JSON.stringify(entry)).digest('hex').slice(0, 16);

// Every line is sealed together with the line before it. Reading stops at the first line that does not fit.
const lines = existsSync(FILE) ? readFileSync(FILE, 'utf8').split('\n').filter(Boolean) : [];
const good = [];
let last = 'start';
for (const line of lines) {
  let entry, sum;
  try { ({ sum, ...entry } = JSON.parse(line)); } catch { break; }
  if (sum !== seal(last, entry)) break;
  good.push(line);
  last = sum;
}
if (good.length < lines.length) {
  appendFileSync('out/journal-damaged.txt', lines.slice(good.length).join('\n') + '\n'); // kept for a person to look at
  writeFileSync(FILE, good.map((line) => line + '\n').join(''));
}
const done = new Set(good.map((line) => JSON.parse(line).task));

for (const { id, branch, title, files } of JSON.parse(readFileSync('agent/tasks.json'))) {
  if (done.has(id)) continue;
  const reply = await fetch('http://stub:3000/commit', { method: 'POST', body: JSON.stringify({ branch, by: 'agent', message: title, files }) });
  const { commit } = await reply.json();
  if (crashPoint === 'after-commit' && crashTask === id) die();
  const entry = { task: id, commit };
  const line = JSON.stringify({ ...entry, sum: seal(last, entry) });
  if (crashPoint === 'half-a-line' && crashTask === id) { appendFileSync(FILE, line.slice(0, 25)); die(); }
  appendFileSync(FILE, line + '\n');
  last = seal(last, entry);
}

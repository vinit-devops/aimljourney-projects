// Runner helper: turns the files a lab's tools wrote into out/checks.csv.
// checks.json has "load", which names files, and "checks", which maps a sentence to an expression
// over those names. A missing file or a broken expression counts as FAIL, never as PASS.
import { readFileSync, writeFileSync } from 'node:fs';

function csv(text) {
  const rows = [];
  let row = [], cell = '', quoted = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (quoted) {
      if (c !== '"') cell += c;
      else if (text[i + 1] === '"') { cell += '"'; i++; } else quoted = false;
    } else if (c === '"') quoted = true;
    else if (c === ',') { row.push(cell); cell = ''; } else if (c === '\n') { row.push(cell); rows.push(row); row = []; cell = ''; } else if (c !== '\r') cell += c;
  }
  if (cell || row.length) { row.push(cell); rows.push(row); }
  const [head, ...body] = rows;
  return body.map(r => Object.fromEntries(head.map((h, i) => [h, r[i]])));
}
function load(path) {
  const text = readFileSync(path, 'utf8');
  if (path.endsWith('.json')) return JSON.parse(text);
  if (path.endsWith('.jsonl')) return text.split('\n').filter(Boolean).map(l => JSON.parse(l));
  return path.endsWith('.csv') ? csv(text) : text;
}

const spec = JSON.parse(readFileSync(process.argv[2], 'utf8'));
const data = {};
for (const [name, path] of Object.entries(spec.load)) {
  try { data[name] = load(path); } catch (e) { console.log(`cannot read ${path}: ${e.message}`); }
}
const quote = s => (/[",\n]/.test(s) ? `"${s.replaceAll('"', '""')}"` : s);
const lines = ['check,result'];
for (const [sentence, expression] of Object.entries(spec.checks)) {
  let ok = false;
  try { ok = new Function(...Object.keys(data), `return (${expression})`)(...Object.values(data)) === true; } catch (e) { console.log(`${sentence}: ${e.message}`); }
  lines.push(`${quote(sentence)},${ok ? 'PASS' : 'FAIL'}`);
}
writeFileSync('out/checks.csv', lines.join('\n') + '\n');

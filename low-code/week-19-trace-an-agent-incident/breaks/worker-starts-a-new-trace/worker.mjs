// Supplied program: one worker takes messages in order, calls the mock model over HTTP and records spans.
// The trace continues only because the worker reads traceparent from the message and sends it on.
import crypto from 'node:crypto';
import fs from 'node:fs';

const s = JSON.parse(fs.readFileSync('settings.json', 'utf8'));
const id = (text, length) => crypto.createHash('sha256').update(text).digest('hex').slice(0, length);
const [, ...rows] = fs.readFileSync('out/jobs.csv', 'utf8').trim().split('\n');
const lines = [];
let free = 0; // virtual time at which the worker is next idle
for (const row of rows) {
  const [message, task, traceparent, question, sent] = row.split(',');
  const n = Number(task.slice(1)), fault = s.faults.find((f) => n >= f.from_task && n <= f.to_task) ?? {};
  const trace = id(`new ${message}`, 32), parent = '';
  const start = Math.max(free, Number(sent)), work = id(`work ${message}`, 16), call = id(`model ${message}`, 16);
  const modelStart = start + 200, modelEnd = modelStart + s.work_ms + (fault.extra_work_ms ?? 0), end = modelEnd + 100;
  const [a, b] = question.split(' + ').map(Number);
  const reply = await fetch('http://stub:3000/', {
    method: 'POST',
    headers: { traceparent: `00-${trace}-${call}-01`, 'Content-Type': 'application/json' },
    body: JSON.stringify({ a, b, wrong: fault.wrong_answer, fail: fault.model_status === 'error' }),
  });
  const model = await reply.json();
  const status = reply.ok ? 'ok' : 'error', tokens = reply.ok ? s.tokens_per_answer : 0;
  const span = (key, traceId, parentId, service, name, from, to, state, used) =>
    lines.push(`INSERT INTO spans VALUES ('${key}', '${traceId}', '${parentId}', '${service}', '${name}', '${task}', ${from}, ${to}, '${state}', ${used});`);
  span(work, trace, parent, 'worker', 'handle task', start, end, status, 0);
  span(call, trace, work, 'worker', 'call model', modelStart, modelEnd, status, 0);
  // The model's span uses only what arrived in the HTTP header.
  span(id(`serve ${message}`, 16), model.trace_id, model.parent_id, 'model', 'generate', modelStart, modelEnd, status, tokens);
  if (reply.ok) lines.push(`INSERT INTO answers (task_id, trace_id, answer, done_ms) VALUES ('${task}', '${trace}', '${model.answer}', ${end});`);
  free = end;
}
fs.writeFileSync('out/worker.sql', lines.join('\n') + '\n');

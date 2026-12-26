// Supplied port with two adapters. The caller sees one shape: { text, tools, finish, tokens, notes } or { error, retry }.
// Rules for the port: translate exactly, or leave a note, or refuse before calling. Never lose something silently.
import fs from 'node:fs';

const read = (file) => JSON.parse(fs.readFileSync(file, 'utf8'));
const { capabilities, finish, errors } = read('mapping.json');
const tool = { name: 'find_order', properties: { order_id: { type: 'integer' } } };
const schema = { type: 'object', required: ['days'], properties: { days: { type: 'integer' } } };

const build = {
  alpha: (c) => ({
    messages: [...(c.system ? [{ role: 'system', content: c.system }] : []), { role: 'user', content: c.ask }],
    ...(c.needs.includes('tool call') && { tools: [{ type: 'function', function: { name: tool.name, parameters: { type: 'object', properties: tool.properties } } }] }),
    ...(c.needs.includes('JSON by schema') && { response_format: { type: 'json_schema', schema } }),
    ...(c.needs.includes('seed') && { seed: 7 }),
  }),
  beta: (c) => ({
    ...(c.system && { system: c.system }),
    messages: [{ role: 'user', content: [
      ...(c.needs.includes('image input') ? [{ type: 'image', data: 'made-up-picture' }] : []),
      { type: 'text', text: c.needs.includes('JSON by schema') ? `${c.ask} Reply only with JSON for this schema: ${JSON.stringify(schema)}` : c.ask }] }],
    ...(c.needs.includes('tool call') && { tools: [{ name: tool.name, input_schema: { type: 'object', properties: tool.properties } }] }),
  }),
};
const parse = {
  alpha: (r) => ({
    text: r.choices[0].message.content,
    tools: (r.choices[0].message.tool_calls ?? []).map((t) => ({ name: t.function.name, input: { arguments: t.function.arguments } })), // arrives as text
    finish: finish.alpha[r.choices[0].finish_reason] ?? 'unknown', tokens: r.usage.prompt_tokens + r.usage.completion_tokens }),
  beta: (r) => ({
    text: r.content.filter((p) => p.type === 'text').map((p) => p.text).join(''),
    tools: r.content.filter((p) => p.type === 'tool_use').map((t) => ({ name: t.name, input: t.input })),
    finish: finish.beta[r.stop_reason] ?? 'unknown', tokens: r.usage.input + r.usage.output }),
};
const code = { alpha: (r) => r.error.code, beta: (r) => r.type };

const rows = [], sent = [];
for (const c of read('cases.json').cases) for (const provider of ['alpha', 'beta']) {
  const row = { case_id: c.id, provider, needs: c.needs.join(', '), called: false, text: '', tools: '', finish: '', tokens: 0, notes: '', error: '', retry: false };
  rows.push(row);
  const refused = c.needs.filter((need) => capabilities[need][provider] === 'refuse');
  if (refused.length) { row.error = `not possible here: ${refused.join(', ')}`; continue; }
  row.notes = c.needs.filter((need) => capabilities[need][provider] === 'lossy').map((need) => `${need} is not guaranteed`).join('; ');
  const body = build[provider](c);
  sent.push({ case_id: c.id, provider, body });
  row.called = true;
  const reply = await fetch(`http://mock:3000/${provider}?case=${c.id}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  const value = await reply.json();
  if (!reply.ok) { [row.error, row.retry] = errors[provider][code[provider](value)] ?? ['unknown error', false]; continue; }
  Object.assign(row, parse[provider](value));
  row.tools = row.tools.map((t) => `${t.name}(${Object.entries(t.input).map(([k, v]) => `${k}: ${typeof v} ${v}`).join(', ')})`).join('; ');
}
const lines = (list) => list.map((x) => JSON.stringify(x)).join('\n') + '\n';
fs.writeFileSync('out/outcomes.jsonl', lines(rows));
fs.writeFileSync('out/sent.jsonl', lines(sent));

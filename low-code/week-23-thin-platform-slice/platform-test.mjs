// Supplied contract test. It sends every case and checks each reply against contract/openapi.json, so the
// contract is the test. `switch <name>` chooses the model adapter for the next start of the platform.
import fs from 'node:fs';

const [action, name] = process.argv.slice(2);
if (action === 'switch') { fs.writeFileSync('out/adapter.txt', name); process.exit(0); }

const contract = JSON.parse(fs.readFileSync('contract/openapi.json', 'utf8'));
const resolve = (schema) => (schema.$ref ? contract.components.schemas[schema.$ref.split('/').pop()] : schema);
function problems(value, raw, where = 'body') { // the part of JSON Schema that this contract uses
  const schema = resolve(raw), kind = Array.isArray(value) ? 'array' : Number.isInteger(value) ? 'integer' : typeof value;
  if (schema.type !== kind) return [`${where} is ${kind} instead of ${schema.type}`];
  if (kind === 'array') return value.flatMap((v, i) => problems(v, schema.items, `${where}[${i}]`));
  if (kind !== 'object') return [];
  return [
    ...schema.required.filter((key) => !(key in value)).map((key) => `${where}.${key} is missing`),
    ...Object.keys(value).flatMap((key) => (schema.properties[key] ? problems(value[key], schema.properties[key], `${where}.${key}`) : schema.additionalProperties === false ? [`${where}.${key} is not in the contract`] : [])),
  ];
}
for (let i = 0; ; i++) { try { await fetch('http://stub:3000/ready'); break; } catch (error) { if (i > 50) throw error; await new Promise((r) => setTimeout(r, 100)); } }
const responses = contract.paths['/v1/ask'].post.responses;
for (const line of fs.readFileSync('fixtures/cases.csv', 'utf8').trim().split('\n').slice(1)) {
  const [id, user, question, expect] = line.split(',');
  const reply = await fetch('http://stub:3000/v1/ask', { method: 'POST', headers: { 'x-demo-user': user }, body: JSON.stringify({ question }) });
  const value = await reply.json();
  const described = responses[reply.status];
  const wrong = described ? problems(value, described.content['application/json'].schema) : [`status ${reply.status} is not in the contract`];
  fs.appendFileSync('out/results.jsonl', JSON.stringify({ case_id: id, adapter: name, user, request_id: value.request_id ?? '', status: reply.status, expected_status: Number(expect), citations: (value.citations ?? []).join(' '), answer: value.answer ?? value.error ?? '', contract_problems: wrong.join('; ') }) + '\n');
}

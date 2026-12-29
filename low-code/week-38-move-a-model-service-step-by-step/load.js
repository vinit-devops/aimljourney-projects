// Supplied k6 script: sends made-up customer messages one after another and writes one line per answer.
import http from 'k6/http';

export const options = { vus: 1, iterations: Number(__ENV.COUNT) };

const texts = [
  n => `My order ${n} has not arrived yet.`,
  n => `Please cancel order ${n}, I bought the wrong size.`,
  n => `The invoice for order ${n} is missing.`,
];
const schema = { type: 'object', properties: { order: { type: 'string', pattern: '^[0-9]{4}$' } }, required: ['order'], additionalProperties: false };

export default function () {
  const order = String(4100 + 37 * __ITER);
  const customer = ['ana', 'ben', 'cal'][__ITER % 3];
  const body = {
    messages: [
      { role: 'system', content: 'Read the message of a customer. Answer with JSON that has one field, order, with the order number from the message.' },
      { role: 'user', content: texts[__ITER % texts.length](order) },
    ],
    temperature: 0, seed: 7, max_tokens: 30,
    response_format: { type: 'json_schema', json_schema: { name: 'order', strict: true, schema } },
  };
  const answer = http.post('http://caddy:8080/v1/chat/completions', JSON.stringify(body), { headers: { 'Content-Type': 'application/json', 'X-Customer': customer }, timeout: '60s' });
  let found = null;
  try { found = JSON.parse(answer.json('choices.0.message.content')).order; } catch { /* an error page has no order number */ }
  const by = { llama: 'old', 'llama-b': 'new' }[answer.headers['X-Answered-By']] || 'nobody';
  console.log(JSON.stringify({ number: __ITER + 1, customer, kind: (__ITER % texts.length) + 1, status: answer.status, by, right: found === order, ms: Math.round(answer.timings.duration) }));
}

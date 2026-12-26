// Two outside services: a card processor and a mailer. They keep running when a worker dies.
import http from 'node:http';
import { readFileSync } from 'node:fs';

const settings = JSON.parse(readFileSync('settings.json'));
const charges = [], requests = [], received = [], applied = new Map();
http.createServer(async (request, response) => {
  let text = '';
  for await (const chunk of request) text += chunk;
  const body = text ? JSON.parse(text) : {};
  let answer = {};
  if (request.url === '/charge') {
    const key = request.headers['idempotency-key'];
    let charge = key && charges.find((c) => c.key === key);
    requests.push({ order: body.order, worker: body.worker, replay: Boolean(charge) });
    if (!charge) charges.push((charge = { id: `CH${charges.length + 1}`, key, order: body.order, amount: body.amount }));
    answer = { id: charge.id };
  } else if (request.url === '/message') {
    received.push(body.id);
    if (!settings.receiver_remembers_messages || !applied.has(body.id)) applied.set(body.id, (applied.get(body.id) ?? 0) + 1);
  } else if (request.url === '/log') {
    answer = { charges, requests, received, applied: [...applied].map(([id, times]) => ({ id, times })) };
  }
  response.end(JSON.stringify(answer));
}).listen(3000);

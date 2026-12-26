// Usage: node worker.mjs <name> <now> [<crash point> <order>]
// Takes orders whose lease is free and runs the steps that have no checkpoint yet.
// Crash points: before-charge, after-charge, after-save. The crash is a real SIGKILL of this process.
import { readFileSync } from 'node:fs';
import { connect } from './lib/postgres.mjs';

const [name, now, crashPoint, crashOrder] = process.argv.slice(2);
const settings = JSON.parse(readFileSync('settings.json'));
const db = await connect();
const crash = (point, order) => {
  if (point === crashPoint && order === crashOrder) process.kill(process.pid, 'SIGKILL');
};
export async function charge(order, amount, worker) {
  const headers = settings.send_idempotency_key ? { 'idempotency-key': `charge-${order}` } : {};
  const reply = await fetch('http://stub:3000/charge', { method: 'POST', headers, body: JSON.stringify({ order, amount, worker }) });
  return (await reply.json()).id;
}

for (const { id, amount } of await db.query`SELECT id, amount FROM orders WHERE state = 'running' ORDER BY id`) {
  const [{ token }] = await db.query`SELECT take_lease(${id}, ${name}, ${now}, ${settings.lease}) AS token`;
  if (token === null) continue; // someone else holds it
  const saved = await db.query`SELECT step FROM checkpoints WHERE order_id = ${id}`;
  for (const step of settings.steps.filter((s) => !saved.some((row) => row.step === s))) {
    let result = 'ok';
    if (step === 'charge') {
      crash('before-charge', id);
      result = await charge(id, amount, name);
      crash('after-charge', id);
    }
    await db.query`SELECT save_step(${id}, ${token}, ${step}, ${result})`;
    if (step === 'charge') crash('after-save', id);
  }
}
db.close();

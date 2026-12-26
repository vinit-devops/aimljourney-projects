// Usage: node relay.mjs [crash-halfway]
// Sends every outbox message and marks it as sent. These are two systems, so a crash can fall between.
import { readFileSync } from 'node:fs';
import { connect } from './lib/postgres.mjs';

const settings = JSON.parse(readFileSync('settings.json'));
const db = await connect();
for (const { id, kind } of await db.query`SELECT id, kind FROM outbox WHERE NOT sent ORDER BY id`) {
  const send = () => fetch('http://stub:3000/message', { method: 'POST', body: JSON.stringify({ id, kind }) });
  const mark = () => db.query`UPDATE outbox SET sent = true WHERE id = ${id}`;
  const [first, second] = settings.relay_order === 'mark-then-send' ? [mark, send] : [send, mark];
  await first();
  if (process.argv[2] === 'crash-halfway') process.kill(process.pid, 'SIGKILL');
  await second();
}
db.close();

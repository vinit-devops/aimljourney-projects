// A worker takes O08, then freezes for longer than its lease. Another worker takes over.
// When the first one wakes up it still believes that it owns the order.
import { readFileSync } from 'node:fs';
import { connect } from './lib/postgres.mjs';

const settings = JSON.parse(readFileSync('settings.json'));
const db = await connect();
const take = async (worker, now) => (await db.query`SELECT take_lease('O08', ${worker}, ${now}, ${settings.lease}) AS token`)[0].token;
const paused = await take('paused', 200);
const successor = await take('successor', 200 + settings.lease);
try {
  await db.query`SELECT save_step('O08', ${paused}, 'reserve', 'ok')`;
} catch (error) {
  await db.query`INSERT INTO refused VALUES ('paused', 'O08', ${error.message})`;
}
console.log(`paused had token ${paused}, successor has token ${successor}`);
db.close();

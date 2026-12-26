// Usage: node snapshot.mjs <label>. Copies our database and the outside services' logs to out/.
import { writeFileSync } from 'node:fs';
import { connect } from './lib/postgres.mjs';

const label = process.argv[2];
const db = await connect();
const tables = {
  orders: await db.query`SELECT id, amount, state, token FROM orders ORDER BY id`,
  checkpoints: await db.query`SELECT * FROM checkpoints ORDER BY order_id, step`,
  outbox: await db.query`SELECT * FROM outbox ORDER BY id`,
  refused: await db.query`SELECT * FROM refused`,
  stock: await db.query`SELECT * FROM stock`,
  ...(await (await fetch('http://stub:3000/log')).json()),
};
writeFileSync(`out/${label}.json`, JSON.stringify(tables));
db.close();

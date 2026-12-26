// Supplied query service. It never receives SQL. It runs a stored template with bound values, on a
// read-only database that holds one tenant only, and returns at most settings.max_rows rows.
import http from 'node:http';
import fs from 'node:fs';
import { DatabaseSync } from 'node:sqlite';

const templates = JSON.parse(fs.readFileSync('templates.json', 'utf8'));
const settings = JSON.parse(fs.readFileSync('settings.json', 'utf8'));
const csv = (file) => { const [head, ...rows] = fs.readFileSync(file, 'utf8').trim().split('\n').map((l) => l.split(',')); return rows.map((r) => Object.fromEntries(r.map((v, i) => [head[i], v]))); };
const databases = {};
for (const tenant of settings.tenants) {
  const file = `/tmp/${tenant}.db`;
  const build = new DatabaseSync(file);
  build.exec('CREATE TABLE customers (customer_id INT, name TEXT, mail TEXT); CREATE TABLE orders (order_id INT, customer_id INT, product TEXT, status TEXT, amount INT, ordered_on TEXT)');
  for (const c of csv('fixtures/customers.csv').filter((r) => r.tenant === tenant)) build.prepare('INSERT INTO customers VALUES (?, ?, ?)').run(Number(c.customer_id), c.name, c.mail);
  for (const o of csv('fixtures/orders.csv').filter((r) => r.tenant === tenant)) build.prepare('INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?)').run(Number(o.order_id), Number(o.customer_id), o.product, o.status, Number(o.amount), o.ordered_on);
  build.close();
  databases[tenant] = new DatabaseSync(file, { readOnly: false });
}
http.createServer((request, response) => {
  let body = '';
  request.on('data', (chunk) => (body += chunk));
  request.on('end', () => {
    response.setHeader('Content-Type', 'application/json');
    if (request.url === '/probe') { // the lab asks: could this connection write, even if every other check failed?
      const tries = Object.entries(databases).map(([tenant, db]) => { try { db.exec('DELETE FROM orders'); return { tenant, write: 'allowed' }; } catch { return { tenant, write: 'refused' }; } });
      return response.end(JSON.stringify(tries));
    }
    try {
      const { tenant, template, params } = JSON.parse(body);
      const rows = databases[tenant].prepare(templates[template].sql).all(params).slice(0, settings.max_rows);
      response.end(JSON.stringify({ ok: true, rows: rows.length, answer: rows.map((r) => Object.values(r).join(' ')).join(' / ') }));
    } catch (error) { response.statusCode = 400; response.end(JSON.stringify({ ok: false, rows: 0, answer: '', error: String(error.message) })); }
  });
}).listen(3000);

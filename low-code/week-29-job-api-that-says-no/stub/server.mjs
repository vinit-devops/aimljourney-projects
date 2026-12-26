// A job API on a real SQLite database, plus a small worker pool for the load test.
// Learners change settings.json and the client flow in n8n, not this file.
import fs from 'node:fs';
import http from 'node:http';
import { DatabaseSync } from 'node:sqlite';

const { api, queue } = JSON.parse(fs.readFileSync('settings.json'));
const db = new DatabaseSync(':memory:');
db.exec(`CREATE TABLE jobs (id INTEGER PRIMARY KEY, key TEXT, document TEXT, state TEXT DEFAULT 'waiting',
         token INTEGER DEFAULT 0, lease_until INTEGER DEFAULT 0, finished_by TEXT)`);
let clock = 0; // virtual milliseconds, so an expired lease does not need a long wait
let late = 0;
const lanes = {};

const routes = {
  'POST /jobs': ({ key, document }) => {
    const seen = api.remember_keys && db.prepare('SELECT * FROM jobs WHERE key = ?').get(key);
    if (seen) return seen.document === document ? [200, { id: seen.id }] : [409, { error: 'this key belongs to another request' }];
    return [202, { id: Number(db.prepare('INSERT INTO jobs (key, document) VALUES (?, ?)').run(key, document).lastInsertRowid) }];
  },
  // Two ways to read a long list. After each page one old job is archived and one new job arrives.
  'GET /jobs': (q) => {
    const size = api.page_size;
    const jobs = q.page
      ? db.prepare('SELECT id, document FROM jobs ORDER BY id LIMIT ? OFFSET ?').all(size, (Number(q.page) - 1) * size)
      : db.prepare('SELECT id, document FROM jobs WHERE id > ? ORDER BY id LIMIT ?').all(Number(q.after || 0), size);
    const more = jobs.length === size && late < 6;
    db.exec('DELETE FROM jobs WHERE id = (SELECT min(id) FROM jobs)');
    if (late < 6) db.prepare('INSERT INTO jobs (key, document) VALUES (?, ?)').run(`late-${++late}`, `late-${late}.pdf`);
    return [200, { jobs, next: jobs.at(-1)?.id ?? null, more: more || jobs.length === size }];
  },
  'GET /all': () => [200, { jobs: db.prepare('SELECT id, document, state, finished_by FROM jobs ORDER BY id').all() }],
  'POST /lease': ({ worker }) => {
    const job = db.prepare(`SELECT * FROM jobs WHERE state <> 'done' AND lease_until <= ? ORDER BY id LIMIT 1`).get(clock);
    if (!job) return [404, { error: 'nothing to do' }];
    db.prepare(`UPDATE jobs SET state = 'running', token = token + 1, lease_until = ? WHERE id = ?`).run(clock + api.lease_ms, job.id);
    return [200, { worker, id: job.id, token: job.token + 1 }];
  },
  'POST /done': ({ worker, id, token }) => {
    const n = db.prepare(`UPDATE jobs SET state = 'done', finished_by = ? WHERE id = ? AND token = ? AND state = 'running'`).run(worker, id, token).changes;
    return n ? [200, { ok: true }] : [409, { error: 'your lease ended and somebody else has this job' }];
  },
  'POST /wait': ({ ms }) => { clock += ms; return [200, { clock }]; },
  // Load test: each lane has its own workers and waiting places. Time is real here.
  'POST /work': ({ lane }) => {
    const l = (lanes[lane] ??= { waiting: 0, busy: 0, max: 0 });
    if (l.waiting >= queue.waiting_places && l.busy >= queue.workers) return [429, { error: 'full, try again later' }, { 'retry-after': '1' }];
    return new Promise((done) => {
      const run = () => { l.busy++; setTimeout(() => { l.busy--; done([200, {}]); l.next.shift()?.(); }, queue.work_ms); };
      l.next ??= [];
      if (l.busy < queue.workers) run();
      else { l.waiting++; l.max = Math.max(l.max, l.waiting); l.next.push(() => { l.waiting--; run(); }); }
    });
  },
  'GET /lanes': () => [200, Object.fromEntries(Object.entries(lanes).map(([k, l]) => [k, { waiting: l.waiting, busy: l.busy, max: l.max }]))],
};

http.createServer(async (req, res) => {
  const url = new URL(req.url, 'http://stub');
  let body = '';
  for await (const part of req) body += part;
  const route = routes[`${req.method} ${url.pathname}`];
  const [status, reply, headers] = route ? await route({ ...Object.fromEntries(url.searchParams), ...(body ? JSON.parse(body) : {}) }) : [404, {}];
  res.writeHead(status, { 'content-type': 'application/json', ...headers }).end(JSON.stringify(reply));
}).listen(3000);

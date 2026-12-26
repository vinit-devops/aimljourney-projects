// Supplied application for the load test. It has a few workers, and requests wait in line for one.
import http from 'node:http';
import fs from 'node:fs';

const { workers, work_ms } = JSON.parse(fs.readFileSync('settings.json', 'utf8')).app;
let busy = 0;
const line = [];
const next = () => {
  if (busy >= workers || !line.length) return;
  busy++;
  const response = line.shift();
  setTimeout(() => { busy--; response.end('{"ok": true}'); next(); }, work_ms);
};
http.createServer((request, response) => { line.push(response); next(); }).listen(3000);

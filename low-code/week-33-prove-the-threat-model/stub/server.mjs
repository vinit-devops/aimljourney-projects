// Supplied: a pass office and two tool services. The rules it follows are in settings.json.
import { createHmac, randomBytes, timingSafeEqual } from 'node:crypto';
import { appendFileSync, readFileSync } from 'node:fs';
import http from 'node:http';

const { people, agent_may, tickets, tools, controls } = JSON.parse(readFileSync('settings.json'));
const key = randomBytes(32); // made at every start and never written down
const sign = (text) => createHmac('sha256', key).update(text).digest('hex');
const used = new Set();

function office({ person, wants, made_for, lives_seconds }) {
  const who = people[person];
  if (!who) return [401, { reason: 'unknown person' }];
  const granted = controls.narrowing ? wants.filter((r) => who.may.includes(r) && agent_may.includes(r)) : wants;
  const lives = Math.min(lives_seconds, controls.longest_life_seconds);
  const claims = { person, agent: 'helper', tenant: who.tenant, rights: granted, made_for, lives, id: randomBytes(8).toString('hex') };
  const body = Buffer.from(JSON.stringify(claims)).toString('base64');
  return [200, { pass: `${body}.${sign(body)}`, granted, lives_seconds: lives }];
}

function refuse(path, header, { ticket, seconds_later }) {
  const [body = '', signature = ''] = (header ?? '').replace('Bearer ', '').split('.');
  const good = Buffer.from(sign(body));
  const given = Buffer.from(signature);
  if (controls.signature && (given.length !== good.length || !timingSafeEqual(given, good))) return 'the pass was changed';
  const pass = JSON.parse(Buffer.from(body, 'base64'));
  if (controls.audience && pass.made_for !== path.split('/')[0]) return 'the pass is for another service';
  if (seconds_later >= pass.lives) return 'the pass is too old';
  if (controls.single_use && used.has(pass.id)) return 'the pass was used before';
  used.add(pass.id);
  if (!pass.rights.includes(tools[path])) return 'the pass does not allow this tool';
  if (controls.tenant_check && tickets[ticket] !== pass.tenant) return 'the ticket belongs to someone else';
  return '';
}

http.createServer(async (request, response) => {
  let text = '';
  for await (const part of request) text += part;
  const input = JSON.parse(text || '{}');
  const path = request.url.slice(1);
  let [status, reply] = path === 'token' ? office(input) : [404, { reason: 'no such tool' }];
  if (tools[path]) {
    const reason = refuse(path, request.headers.authorization, input);
    [status, reply] = reason ? [403, { reason }] : [200, { done: path }];
    if (!reason || controls.audit_refusals) appendFileSync('out/audit.jsonl', JSON.stringify({ call: input.call, tool: path, status, reason }) + '\n');
  }
  response.writeHead(status, { 'content-type': 'application/json' }).end(JSON.stringify(reply));
}).listen(3000);

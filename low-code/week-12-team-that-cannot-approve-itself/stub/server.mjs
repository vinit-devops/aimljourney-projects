// A small Model Context Protocol server for booking rooms. It speaks protocol version 2026-07-28 over
// Streamable HTTP and answers server/discover, tools/list and tools/call with plain JSON.
// Rules that an agent must not decide are enforced here: who may call what, and what an approval covers.
import http from 'node:http';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';

const VERSION = '2026-07-28';
const settings = JSON.parse(readFileSync('settings.json'));
const rooms = JSON.parse(readFileSync('fixtures/rooms.json'));
const tokens = new Map(
  readFileSync('fixtures/tokens.csv', 'utf8').trim().split('\n').slice(1).map((line) => {
    const [who, token, scopes, audience, state] = line.split(',');
    return [token, { who, scopes: scopes.split(' '), audience, state }];
  }),
);
const proposals = new Map(), approvals = new Map(), bookings = [], refused = [];
let minutes = 0; // the lab's clock, moved by clock.mjs

const text = { type: 'string' }, whole = { type: 'integer' };
const object = (properties, optional = []) => ({
  type: 'object', properties, additionalProperties: false,
  required: Object.keys(properties).filter((name) => !optional.includes(name)),
});
const booking = { task: text, room: text, day: text, seats: whole };
const TOOLS = {
  approve_booking: { scope: 'bookings.approve', description: 'Approve one proposed booking. For people only.', inputSchema: object({ proposal: text, valid_minutes: whole }) },
  book_room: { scope: 'bookings.write', description: 'Book a room. Needs an approval for exactly this booking.', inputSchema: object({ ...booking, approval: text }) },
  find_rooms: { scope: 'rooms.read', description: 'List rooms with enough seats, cheapest first.', inputSchema: object({ city: text, seats: whole }) },
  propose_booking: { scope: 'bookings.propose', description: 'Ask for a booking. Nothing is booked yet.', inputSchema: object(booking) },
};

// The same booking always gives the same hash, whatever the order of its fields.
const hash = (value) => createHash('sha256').update(JSON.stringify(Object.entries(value).sort())).digest('hex').slice(0, 12);
class Refusal extends Error {}
const refuse = (why) => { throw new Refusal(why); };

const RUN = {
  find_rooms: ({ city, seats }) => ({ rooms: rooms.filter((r) => r.city === city && r.seats >= seats).sort((a, b) => a.price - b.price) }),
  propose_booking: (args, caller) => {
    const proposal = `P-${hash(args)}`;
    proposals.set(proposal, { payload: args, by: caller.who });
    return { proposal, payload: args };
  },
  approve_booking: ({ proposal, valid_minutes }, caller) => {
    const found = proposals.get(proposal) ?? refuse('there is no such proposal');
    if (found.by === caller.who && !settings.proposer_may_approve) refuse('nobody can approve their own proposal');
    const approval = `A-${hash({ proposal, by: caller.who })}`;
    approvals.set(approval, { proposal, expires: minutes + valid_minutes, used: false });
    return { approval, covers: found.payload };
  },
  book_room: ({ approval, ...args }, caller) => {
    const found = approvals.get(approval) ?? refuse('there is no such approval');
    if (found.used) refuse('this approval was already used');
    if (minutes > found.expires) refuse('this approval has expired');
    if (settings.approval_covers === 'exact booking' && `P-${hash(args)}` !== found.proposal) refuse('this is not the booking that was approved');
    found.used = true;
    bookings.push({ ...args, approval, by: caller.who });
    return { booked: true, ...args };
  },
};

function wrongArguments(schema, args) {
  if (typeof args !== 'object' || args === null) return 'arguments must be an object';
  const missing = schema.required.find((name) => !(name in args));
  if (missing) return `missing argument: ${missing}`;
  for (const [name, value] of Object.entries(args)) {
    const type = schema.properties[name]?.type;
    if (!type) return `unknown argument: ${name}`;
    if (type === 'integer' ? !Number.isInteger(value) : typeof value !== 'string') return `${name} must be of type ${type}`;
  }
}

function handle(headers, message) {
  const { id, method, params = {} } = message;
  const error = (status, code, text, data) => ({ status, body: { jsonrpc: '2.0', id, error: { code, message: text, data } } });
  const result = (value) => ({
    status: 200,
    body: { jsonrpc: '2.0', id, result: { resultType: 'complete', ...value, _meta: { 'io.modelcontextprotocol/serverInfo': { name: 'room-desk', version: '1.0.0' } } } },
  });

  // 1. Who is calling? A token made for another service is as useless as no token.
  const caller = tokens.get((headers.authorization ?? '').replace(/^Bearer /, ''));
  const problem = !caller ? 'unknown token' : caller.state === 'revoked' ? 'revoked token'
    : caller.audience !== 'room-desk' && settings.check_audience ? 'token for another service' : '';
  if (problem) return { ...error(401, -32600, problem), challenge: 'Bearer error="invalid_token"' };

  // 2. Is it a well-formed request for a version we speak? Headers must repeat what the body says.
  const version = params._meta?.['io.modelcontextprotocol/protocolVersion'];
  if (headers['mcp-protocol-version'] !== version || headers['mcp-method'] !== method || (method === 'tools/call' && headers['mcp-name'] !== params.name))
    return error(400, -32020, 'a header does not match the body');
  if (version !== VERSION) return error(400, -32022, 'unsupported protocol version', { supported: [VERSION], requested: version });
  if (!params._meta['io.modelcontextprotocol/clientCapabilities']) return error(400, -32602, 'client capabilities are missing');

  // 3. Do it.
  if (method === 'server/discover') return result({ supportedVersions: [VERSION], capabilities: { tools: {} }, ttlMs: 0, cacheScope: 'private' });
  if (method === 'tools/list') {
    const tools = Object.entries(TOOLS).filter(([, t]) => caller.scopes.includes(t.scope));
    return result({ tools: tools.map(([name, { description, inputSchema }]) => ({ name, description, inputSchema })), ttlMs: 0, cacheScope: 'private' });
  }
  if (method !== 'tools/call') return error(404, -32601, 'method not found');
  const tool = TOOLS[params.name];
  if (!tool) return error(200, -32602, 'unknown tool');
  if (!caller.scopes.includes(tool.scope))
    return { ...error(403, -32600, `needs the scope ${tool.scope}`), challenge: `Bearer error="insufficient_scope", scope="${tool.scope}"` };
  const wrong = wrongArguments(tool.inputSchema, params.arguments);
  try {
    const value = wrong ? refuse(wrong) : RUN[params.name](params.arguments, caller);
    return result({ content: [{ type: 'text', text: JSON.stringify(value) }], structuredContent: value, isError: false });
  } catch (failure) {
    if (!(failure instanceof Refusal)) throw failure;
    refused.push({ who: caller.who, tool: params.name, why: failure.message });
    return result({ content: [{ type: 'text', text: failure.message }], isError: true });
  }
}

http.createServer(async (request, response) => {
  let body = '';
  for await (const chunk of request) body += chunk;
  const send = (status, value, extra = {}) => {
    response.writeHead(status, { 'content-type': 'application/json', ...extra });
    response.end(JSON.stringify(value));
  };
  // Two doors that only the lab uses. They are not part of MCP.
  if (request.url === '/lab/clock') return send(200, { minutes: (minutes += JSON.parse(body).add) });
  if (request.url === '/lab/log') return send(200, { bookings, refused });
  if (request.url !== '/mcp') return send(404, {});
  if (request.method !== 'POST') return send(405, {});
  if (request.headers.origin) return send(403, { jsonrpc: '2.0', error: { code: -32600, message: 'web pages may not call this server' } });
  let message;
  try { message = JSON.parse(body); } catch { return send(400, { jsonrpc: '2.0', error: { code: -32700, message: 'parse error' } }); }
  const { status, body: answer, challenge } = handle(request.headers, message);
  send(status, answer, challenge ? { 'www-authenticate': challenge } : {});
}).listen(3000);

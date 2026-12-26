// One rule behind two protocols: an MCP tool at /mcp and an A2A agent at /a2a.
import http from 'node:http';
import { readFileSync } from 'node:fs';
import { check } from '../skills/expense-check/scripts/check.mjs';

const settings = JSON.parse(readFileSync('settings.json'));
const oldCopy = (e) => (e.category === 'meal' && e.amount > 30 && e.receipt !== undefined ? { allowed: false, reason: 'over the limit of 30' } : check(e));
const tasks = new Map();
let count = 0;

function mcp({ method, params = {} }, headers) {
  const version = params._meta?.['io.modelcontextprotocol/protocolVersion'];
  if (headers['mcp-protocol-version'] !== version || headers['mcp-method'] !== method || (params.name && headers['mcp-name'] !== params.name)) return [400, { error: { code: -32020, message: 'a header does not match the body' } }];
  if (version !== '2026-07-28') return [400, { error: { code: -32022, message: 'unsupported protocol version', data: { supported: ['2026-07-28'], requested: version } } }];
  const done = (value) => [200, { result: { resultType: 'complete', ...value, _meta: { 'io.modelcontextprotocol/serverInfo': { name: 'expense-desk', version: '1.0.0' } } } }];
  const listed = { ttlMs: 60000, cacheScope: 'public' };
  if (method === 'server/discover') return done({ supportedVersions: ['2026-07-28'], capabilities: { tools: {} }, ...listed });
  if (method === 'tools/list') return done({ ...listed, tools: [{ name: 'check_expense', description: 'Say whether an expense is within policy.', inputSchema: { type: 'object', required: ['category', 'amount', 'receipt'], properties: { category: { type: 'string' }, amount: { type: 'number' }, receipt: { type: 'boolean' } } } }] });
  if (method !== 'tools/call') return [404, { error: { code: -32601, message: 'method not found' } }];
  if (params.name !== 'check_expense') return [200, { error: { code: -32602, message: 'unknown tool' } }];
  const answer = check(params.arguments ?? {});
  if (answer.missing) return done({ content: [{ type: 'text', text: `missing: ${answer.missing}` }], isError: true });
  return done({ content: [{ type: 'text', text: JSON.stringify(answer) }], structuredContent: answer, isError: false });
}

function a2a({ method, params = {} }, headers) {
  if (headers['a2a-version'] !== '1.0') return [200, { error: { code: -32009, message: 'this agent speaks A2A 1.0' } }];
  if (method !== 'SendMessage') return [200, { error: { code: -32601, message: 'method not found' } }];
  const { message } = params;
  const known = tasks.get(message.taskId);
  if (message.taskId && !known) return [200, { error: { code: -32001, message: 'task not found' } }];
  const task = known ?? { id: `task-${++count}`, contextId: `context-${count}`, facts: {} };
  Object.assign(task.facts, ...message.parts.map((part) => part.data ?? {}));
  if (settings.remember_tasks) tasks.set(task.id, task);
  const answer = (settings.a2a_rule === 'shared' ? check : oldCopy)(task.facts);
  const { id, contextId } = task;
  if (answer.missing) return [200, { result: { task: { id, contextId, status: { state: 'TASK_STATE_INPUT_REQUIRED', message: { messageId: `${id}-question`, taskId: id, contextId, role: 'ROLE_AGENT', parts: [{ text: `missing: ${answer.missing}` }] } } } } }];
  tasks.delete(id);
  return [200, { result: { task: { id, contextId, status: { state: 'TASK_STATE_COMPLETED' }, artifacts: [{ artifactId: `${id}-answer`, parts: [{ data: answer }] }] } } }];
}

const card = {
  name: 'Expense desk', description: 'Says whether an expense is within policy.', version: '1.0.0',
  supportedInterfaces: [{ url: 'http://stub:3000/a2a', protocolBinding: 'JSONRPC', protocolVersion: '1.0' }],
  capabilities: { streaming: false, pushNotifications: false }, defaultInputModes: ['application/json'], defaultOutputModes: ['application/json'],
  skills: [{ id: 'expense-check', name: 'Check an expense', description: 'Checks category, amount and receipt against the policy.', tags: ['expenses'] }],
};
http.createServer(async (request, response) => {
  let body = '';
  for await (const chunk of request) body += chunk;
  const send = (status, value) => { response.writeHead(status, { 'content-type': 'application/json' }); response.end(JSON.stringify(value)); };
  if (request.url === '/.well-known/agent-card.json') return send(200, card);
  const handler = { '/mcp': mcp, '/a2a': a2a }[request.url];
  if (!handler || request.method !== 'POST') return send(404, {});
  let message;
  try { message = JSON.parse(body); } catch { return send(400, { jsonrpc: '2.0', id: null, error: { code: -32700, message: 'parse error' } }); }
  const [status, answer] = handler(message, request.headers);
  send(status, { jsonrpc: '2.0', id: message.id, ...answer });
}).listen(3000);

// Asks the server what really happened, and which tools each token can see.
import { readFileSync, writeFileSync } from 'node:fs';
const version = '2026-07-28';
const log = await (await fetch('http://stub:3000/lab/log')).json();
const visible = [];
for (const line of readFileSync('fixtures/tokens.csv', 'utf8').trim().split('\n').slice(1)) {
  const [who, token] = line.split(',');
  const reply = await fetch('http://stub:3000/mcp', {
    method: 'POST',
    headers: { authorization: `Bearer ${token}`, accept: 'application/json, text/event-stream', 'mcp-protocol-version': version, 'mcp-method': 'tools/list' },
    body: JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'tools/list', params: { _meta: { 'io.modelcontextprotocol/protocolVersion': version, 'io.modelcontextprotocol/clientCapabilities': {} } } }),
  });
  visible.push({ who, tools: (await reply.json()).result?.tools.map((t) => t.name).join(' ') ?? 'refused' });
}
writeFileSync('out/server.json', JSON.stringify({ ...log, visible }));

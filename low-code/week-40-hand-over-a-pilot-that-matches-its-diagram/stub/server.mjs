// Supplied program: plays the cloud provider. It writes down everything it receives, so you can read
// exactly which words left the office. Its answer is always the same sentence.
import { appendFileSync } from 'node:fs';
import { createServer } from 'node:http';

createServer((request, response) => {
  let body = '';
  request.on('data', part => { body += part; });
  request.on('end', () => {
    const { messages = [] } = JSON.parse(body || '{}');
    appendFileSync('out/cloud-received.jsonl', JSON.stringify({ request: `${request.method} ${request.url}`, text: messages.map(m => m.content).join('\n') }) + '\n');
    response.setHeader('Content-Type', 'application/json');
    response.end(JSON.stringify({
      id: 'made-up', object: 'chat.completion', created: 0, model: 'cloud',
      choices: [{ index: 0, finish_reason: 'stop', message: { role: 'assistant', content: 'A made-up answer from the cloud.' } }],
      usage: { prompt_tokens: 1, completion_tokens: 1, total_tokens: 2 },
    }));
  });
}).listen(9000);

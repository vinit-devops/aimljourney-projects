// Supplied service: a mock model that adds two numbers, and records its own span under the caller's trace.
import http from 'node:http';

const parse = (header) => /^00-([0-9a-f]{32})-([0-9a-f]{16})-[0-9a-f]{2}$/.exec(header ?? '');

http.createServer((request, response) => {
  let body = '';
  request.on('data', (chunk) => (body += chunk));
  request.on('end', () => {
    const context = parse(request.headers.traceparent); // the W3C header, exactly as it arrived
    const { a, b, wrong, fail } = JSON.parse(body);
    response.statusCode = fail ? 500 : 200;
    response.setHeader('Content-Type', 'application/json');
    response.end(JSON.stringify({ answer: wrong ? a + b + 1 : a + b, trace_id: context?.[1] ?? '', parent_id: context?.[2] ?? '' }));
  });
}).listen(3000);

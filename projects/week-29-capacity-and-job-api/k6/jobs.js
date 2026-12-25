// Open-model load test for the locally served app. k6 is a separate program and is not run by
// this project's checks. Only point it at a service you own.
import http from 'k6/http';
import { check } from 'k6';
import { Rate } from 'k6/metrics';

const refused = new Rate('refused');
const rate = Number(__ENV.RATE || 3);

// A 429 or 503 is the service doing its job, so count it apart from real failures.
http.setResponseCallback(http.expectedStatuses(202, 429, 503));

export const options = {
  scenarios: {
    submit: {
      executor: 'constant-arrival-rate', // keeps sending even when answers slow down
      rate: rate,
      timeUnit: '1s',
      duration: __ENV.DURATION || '60s',
      preAllocatedVUs: 20,
      maxVUs: 200,
    },
  },
  thresholds: {
    http_req_failed: ['rate<0.01'],
    http_req_duration: ['p(95)<200'],
    refused: ['rate<0.01'],
    dropped_iterations: ['count==0'], // otherwise the generator, not the service, was too slow
  },
};

export default function () {
  const response = http.post(
    `${__ENV.BASE_URL || 'http://127.0.0.1:8029'}/v1/jobs`,
    JSON.stringify({ kind: 'summarise', document: 'meeting.txt' }),
    {
      headers: {
        'Content-Type': 'application/json',
        'X-API-Key': 'local-acme',
        'Idempotency-Key': `k6-${Date.now()}-${__VU}-${__ITER}`,
      },
    },
  );
  refused.add(response.status !== 202);
  check(response, {
    'accepted, or refused with a hint': (r) => r.status === 202 || Boolean(r.headers['Retry-After']),
  });
}

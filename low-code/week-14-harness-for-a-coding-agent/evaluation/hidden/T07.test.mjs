import { test } from 'node:test';
import { deepEqual as same } from 'node:assert/strict';
import { shipping } from '../src/service/shipping.mjs';

test('shipping', () => {
  same(shipping(49.99), 4.9);
  same(shipping(120), 0);
});

import { test } from 'node:test';
import { deepEqual as same } from 'node:assert/strict';
import { shipping } from '../src/service/shipping.mjs';

test('shipping', () => {
  same(shipping(50), 0);
  same(shipping(20), 4.9);
});

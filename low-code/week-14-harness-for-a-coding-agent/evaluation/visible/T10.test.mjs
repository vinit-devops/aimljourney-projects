import { test } from 'node:test';
import { deepEqual as same } from 'node:assert/strict';
import { total } from '../src/service/cart.mjs';

test('total', () => {
  same(Number(total([{ sku: 'tea' }])), 3.5);
});

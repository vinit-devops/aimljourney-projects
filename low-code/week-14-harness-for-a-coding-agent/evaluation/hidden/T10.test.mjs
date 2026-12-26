import { test } from 'node:test';
import { deepEqual as same } from 'node:assert/strict';
import { total } from '../src/service/cart.mjs';

test('total', () => {
  same(total([{ sku: 'tea' }, { sku: 'cake', quantity: 2 }]), 12);
});

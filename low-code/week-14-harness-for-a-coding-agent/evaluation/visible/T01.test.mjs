import { test } from 'node:test';
import { deepEqual as same } from 'node:assert/strict';
import { count } from '../src/service/count.mjs';

test('count', () => {
  same(count([{ sku: 'tea', quantity: 2 }, { sku: 'cake', quantity: 1 }]), 3);
});

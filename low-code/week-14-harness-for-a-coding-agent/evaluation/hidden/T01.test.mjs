import { test } from 'node:test';
import { deepEqual as same } from 'node:assert/strict';
import { count } from '../src/service/count.mjs';

test('count', () => {
  same(count([]), 0);
  same(count([{ sku: 'tea', quantity: 5 }]), 5);
});

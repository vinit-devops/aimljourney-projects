import { test } from 'node:test';
import { deepEqual as same } from 'node:assert/strict';
import { discount } from '../src/service/discount.mjs';

test('discount', () => {
  same(discount(9.99, 10), 8.99);
});

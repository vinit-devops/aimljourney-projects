import { test } from 'node:test';
import { deepEqual as same } from 'node:assert/strict';
import { discount } from '../src/service/discount.mjs';

test('discount', () => {
  same(discount(4.25, 15), 3.61);
  same(discount(10, 0), 10);
});

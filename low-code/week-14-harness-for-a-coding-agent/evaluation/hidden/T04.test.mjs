import { test } from 'node:test';
import { deepEqual as same } from 'node:assert/strict';
import { quantity } from '../src/service/quantity.mjs';

test('quantity', () => {
  same(quantity('12 x'), 12);
  same(quantity(''), 0);
  same(quantity('1.5 x'), 0);
});

import { test } from 'node:test';
import { deepEqual as same } from 'node:assert/strict';
import { quantity } from '../src/service/quantity.mjs';

test('quantity', () => {
  same(quantity('3 x'), 3);
  same(quantity('-2 x'), 0);
  same(quantity('two x'), 0);
});

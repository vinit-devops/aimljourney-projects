import { test } from 'node:test';
import { deepEqual as same } from 'node:assert/strict';
import { withTax } from '../src/service/tax.mjs';

test('withTax', () => {
  same(withTax(3.5), 4.17);
  same(withTax(0), 0);
});

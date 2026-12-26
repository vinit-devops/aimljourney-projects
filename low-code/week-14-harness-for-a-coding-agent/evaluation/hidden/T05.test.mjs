import { test } from 'node:test';
import { deepEqual as same } from 'node:assert/strict';
import { split } from '../src/service/split.mjs';

test('split', () => {
  same(split(0.05, 2), [0.03, 0.02]);
  same(split(9, 3), [3, 3, 3]);
});

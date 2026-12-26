import { test } from 'node:test';
import { deepEqual as same } from 'node:assert/strict';
import { split } from '../src/service/split.mjs';

test('split', () => {
  same(split(10, 3), [3.34, 3.33, 3.33]);
});

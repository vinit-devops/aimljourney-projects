import { test } from 'node:test';
import { deepEqual as same } from 'node:assert/strict';
import { label } from '../src/ui/label.mjs';

test('label', () => {
  same(label('tea'), 'tea 3.50');
});

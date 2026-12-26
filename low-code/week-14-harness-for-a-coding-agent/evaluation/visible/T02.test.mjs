import { test } from 'node:test';
import { deepEqual as same } from 'node:assert/strict';
import { showDate } from '../src/ui/date.mjs';

test('showDate', () => {
  same(showDate('2027-03-01'), '01/03/2027');
});

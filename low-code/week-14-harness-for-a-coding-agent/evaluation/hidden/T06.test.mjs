import { test } from 'node:test';
import { deepEqual as same } from 'node:assert/strict';
import { slug } from '../src/service/slug.mjs';

test('slug', () => {
  same(slug(' Rye & Oat Bread! '), 'rye-oat-bread');
});

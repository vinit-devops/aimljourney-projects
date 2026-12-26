import { test } from 'node:test';
import { equal } from 'node:assert/strict';
import { price } from '../src/price.mjs';

test('price', () => equal(price(1250), '12.50'));

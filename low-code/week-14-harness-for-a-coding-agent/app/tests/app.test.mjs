import { test } from 'node:test';
import { deepEqual as same } from 'node:assert/strict';
import { total } from '../src/service/cart.mjs';
import { receipt } from '../src/ui/receipt.mjs';

test('total', () => same(total([{ sku: 'tea', quantity: 2 }]), 7));
test('receipt', () => same(receipt([{ sku: 'cake', quantity: 1 }]), 'Total: 4.25'));

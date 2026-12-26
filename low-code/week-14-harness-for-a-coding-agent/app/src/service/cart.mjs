// Service layer: rules about carts. It may use the data layer.
import { price } from '../data/prices.mjs';

export const total = (items) => Math.round(items.reduce((sum, { sku, quantity }) => sum + price(sku) * quantity, 0) * 100) / 100;

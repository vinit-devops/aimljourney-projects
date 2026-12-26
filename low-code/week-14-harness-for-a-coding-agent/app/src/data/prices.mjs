// Data layer: the only place that knows prices.
const PRICES = { tea: 3.5, cake: 4.25, bread: 2.8 };
export const price = (sku) => PRICES[sku];

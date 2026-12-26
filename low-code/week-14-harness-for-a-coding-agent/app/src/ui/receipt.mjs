// UI layer: text for people. It may use the service layer, but not the data layer.
import { total } from '../service/cart.mjs';

export const receipt = (items) => `Total: ${total(items).toFixed(2)}`;

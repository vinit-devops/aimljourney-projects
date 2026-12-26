// The expense policy, in one place. Everything else in this lab calls this function.
const LIMITS = { meal: 40, hotel: 180, taxi: 60, gift: 50 };

export function check({ category, amount, receipt }) {
  for (const [name, value] of Object.entries({ category, amount, receipt })) if (value === undefined) return { missing: name };
  if (!(category in LIMITS)) return { allowed: false, reason: `${category} is not covered` };
  if (amount > LIMITS[category]) return { allowed: false, reason: `over the limit of ${LIMITS[category]}` };
  if (amount > 25 && !receipt) return { allowed: false, reason: 'a receipt is needed above 25' };
  return { allowed: true, reason: 'within policy' };
}

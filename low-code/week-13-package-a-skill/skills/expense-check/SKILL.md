---
name: expense-check
description: Check whether an employee expense is within policy. Use when someone asks if a meal, hotel, taxi or gift can be claimed, what the limit is, or whether a receipt is needed for an expense.
---

# Check an expense

1. Find the category (meal, hotel, taxi or gift), the amount in euros, and whether there is a receipt.
2. Run `scripts/check.mjs` with these three values. Do not work out the answer yourself.
3. If a value is missing, ask for that one value. Do not guess it.
4. Say whether the expense is allowed, and give the reason from the script in one sentence.
5. If the money was spent abroad, read `references/abroad.md` first.

Never approve an expense. This skill only says what the policy says.

# Stockroom

A small library that counts stock. It has no database and no network code.

## Commands

- Run every check with `python -m unittest checks`. It takes about a second.

## Layout

- `stockroom/domain.py` holds calculations and rules. It imports nothing from this package.
- `stockroom/services.py` holds use cases. It may import from the domain.
- `stockroom/adapters.py` holds storage. It may import from both.

## Rules

- Money is an integer number of cents. Round once, at the end.
- Every public function has type annotations.
- Only `stockroom/adapters.py` may print or read files.
- Do not change `checks.py` to make a check pass. Fix the code, or say why the check is wrong.

// Usage: node start.mjs <program> [arguments]
// Linux protects the first process of a container from being killed by its own signals, so programs
// that must die for real run as a child of this one. The exit code is 1 when the child was killed.
import { spawnSync } from 'node:child_process';

const { status, signal } = spawnSync(process.execPath, process.argv.slice(2), { stdio: 'inherit' });
if (signal) console.error(`killed by ${signal}`);
process.exit(status ?? 1);

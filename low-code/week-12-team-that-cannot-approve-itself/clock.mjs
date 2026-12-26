// Usage: node clock.mjs <minutes>. Moves the server's clock, so that nobody has to wait for an approval to expire.
await fetch('http://stub:3000/lab/clock', { method: 'POST', body: JSON.stringify({ add: Number(process.argv[2]) }) });

// Supplied program: asks the query service whether its database connections could write.
console.log(await (await fetch('http://stub:3000/probe', { method: 'POST' })).text());

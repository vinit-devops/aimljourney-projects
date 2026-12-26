// Asks the code host for its log and for the history of main.
import { writeFileSync } from 'node:fs';
writeFileSync('out/state.json', await (await fetch('http://stub:3000/state')).text());

// Supplied program. `sign` writes a manifest of dataset hashes and signs it; `verify` checks files against it.
// The key pair is made when you run the lab and lives only in this run's scratch folder. It proves nothing
// about who you are. A real release would use a managed key or keyless signing, as Sigstore does.
import crypto from 'node:crypto';
import fs from 'node:fs';

const [action, report] = process.argv.slice(2);
const sha = (file) => crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex');
const names = ['dataset-v1.csv', 'dataset-v2.csv'];

if (action === 'sign') {
  const { publicKey, privateKey } = crypto.generateKeyPairSync('ed25519');
  const raw = fs.readdirSync('fixtures/raw').sort().map((name) => ({ name, sha256: sha(`fixtures/raw/${name}`) }));
  const manifest = JSON.stringify({ built_from: raw, artifacts: names.map((name) => ({ name, sha256: sha(`out/${name}`) })) }, null, 2);
  fs.writeFileSync('out/manifest.json', manifest);
  fs.writeFileSync('out/manifest.sig', crypto.sign(null, Buffer.from(manifest), privateKey).toString('base64'));
  fs.writeFileSync('out/public-key.txt', publicKey.export({ type: 'spki', format: 'der' }).toString('base64'));
} else {
  const manifest = fs.readFileSync('out/manifest.json');
  const publicKey = crypto.createPublicKey({ key: Buffer.from(fs.readFileSync('out/public-key.txt', 'utf8'), 'base64'), type: 'spki', format: 'der' });
  const signature = crypto.verify(null, manifest, publicKey, Buffer.from(fs.readFileSync('out/manifest.sig', 'utf8'), 'base64'));
  const rows = JSON.parse(manifest).artifacts.map((a) => {
    const actual = sha(`out/${a.name}`); // hash the file itself, not what the manifest claims
    return `${a.name},${actual},${signature},${a.sha256 === actual}`;
  });
  fs.writeFileSync(`out/${report}`, ['artifact,sha256,signature_valid,hash_matches', ...rows, ''].join('\n'));
}

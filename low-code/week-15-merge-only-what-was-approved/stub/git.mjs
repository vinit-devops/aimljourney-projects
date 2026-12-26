// Reads and writes Git's own object format, so that the real Git can open the repository.
import { createHash } from 'node:crypto';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { deflateSync, inflateSync } from 'node:zlib';

const GIT = 'out/repo/.git';
const place = (hash) => `${GIT}/objects/${hash.slice(0, 2)}/${hash.slice(2)}`;

export function init() {
  if (existsSync(GIT)) return;
  for (const folder of ['objects', 'refs/heads']) mkdirSync(`${GIT}/${folder}`, { recursive: true });
  writeFileSync(`${GIT}/HEAD`, 'ref: refs/heads/main\n');
  writeFileSync(`${GIT}/config`, '[core]\n\trepositoryformatversion = 0\n\tbare = false\n');
}
function write(type, content) {
  const body = Buffer.concat([Buffer.from(`${type} ${content.length}\0`), content]);
  const hash = createHash('sha1').update(body).digest('hex');
  mkdirSync(place(hash).slice(0, -39), { recursive: true });
  if (!existsSync(place(hash))) writeFileSync(place(hash), deflateSync(body));
  return hash;
}
const read = (hash) => { const body = inflateSync(readFileSync(place(hash))); return body.subarray(body.indexOf(0) + 1); };

// files: { 'src/a.mjs': 'text' }
export function writeTree(files) {
  const here = new Map();
  for (const [path, text] of Object.entries(files)) {
    const [first, ...rest] = path.split('/');
    if (rest.length) here.set(first, { ...here.get(first), [rest.join('/')]: text }); else here.set(first, text);
  }
  const key = ([name, value]) => (typeof value === 'string' ? name : `${name}/`);
  const entries = [...here].sort((a, b) => (key(a) < key(b) ? -1 : 1)).map(([name, value]) => {
    const [mode, hash] = typeof value === 'string' ? ['100644', write('blob', Buffer.from(value))] : ['40000', writeTree(value)];
    return Buffer.concat([Buffer.from(`${mode} ${name}\0`), Buffer.from(hash, 'hex')]);
  });
  return write('tree', Buffer.concat(entries));
}
export function readTree(hash, prefix = '') {
  const body = read(hash), files = {};
  for (let at = 0; at < body.length;) {
    const zero = body.indexOf(0, at), [mode, name] = body.toString('utf8', at, zero).split(' ');
    const child = body.toString('hex', zero + 1, zero + 21);
    if (mode === '40000') Object.assign(files, readTree(child, `${prefix}${name}/`)); else files[prefix + name] = read(child).toString();
    at = zero + 21;
  }
  return files;
}
// The date is counted from the number of commits before this one, so that every run gives the same hashes.
export function writeCommit({ tree, parents, by, message, step }) {
  const who = `${by} <${by}@example.com> ${1800000000 + step * 60} +0000`;
  return write('commit', Buffer.from([`tree ${tree}`, ...parents.map((p) => `parent ${p}`), `author ${who}`, `committer ${who}`, '', message, ''].join('\n')));
}
export function readCommit(hash) {
  const [head, ...rest] = read(hash).toString().split('\n\n'), all = head.split('\n').map((l) => l.split(' '));
  return { commit: hash, tree: all[0][1], parents: all.filter((l) => l[0] === 'parent').map((l) => l[1]), by: all.find((l) => l[0] === 'author')[1], message: rest.join('\n\n').trim() };
}
export const setBranch = (name, hash) => writeFileSync(`${GIT}/refs/heads/${name}`, `${hash}\n`);
export const getBranch = (name) => (existsSync(`${GIT}/refs/heads/${name}`) ? readFileSync(`${GIT}/refs/heads/${name}`, 'utf8').trim() : null);
export function history(hash, seen = new Map()) {
  if (seen.has(hash)) return seen;
  const commit = readCommit(hash);
  seen.set(hash, commit);
  for (const parent of commit.parents) history(parent, seen);
  return seen;
}

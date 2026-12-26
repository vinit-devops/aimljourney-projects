// A small code host with a protected main branch. The repository it writes is a real Git repository.
import http from 'node:http';
import { spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { mkdirSync, mkdtempSync, readFileSync, readdirSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import * as git from './git.mjs';

const settings = JSON.parse(readFileSync('settings.json'));
const events = [], approvals = [];
const PEOPLE = new Set(['lead', 'reviewer']); // the agent is not one of them
const appFiles = (folder) => Object.fromEntries(readdirSync(folder, { recursive: true, withFileTypes: true }).filter((e) => e.isFile()).map((e) => [join(e.parentPath, e.name).slice('app/'.length), readFileSync(join(e.parentPath, e.name), 'utf8')]));
const treeOf = (commit) => git.readCommit(commit).tree;
const filesOf = (commit) => git.readTree(treeOf(commit));
const refuse = (why) => ({ done: false, why });
let step = 0;
const commit = (tree, parents, by, message) => git.writeCommit({ tree, parents, by, message, step: ++step });

git.init();
if (!git.getBranch('main')) git.setBranch('main', commit(git.writeTree(appFiles('app')), [], 'lead', 'First version'));
const bases = new Map(); // branch -> the commit of main that it started from

// What a branch changes: each file before and after. The hash of that is what a person approves.
function change(branch) {
  const before = filesOf(bases.get(branch)), after = filesOf(git.getBranch(branch));
  const paths = [...new Set([...Object.keys(before), ...Object.keys(after)])].sort().filter((p) => before[p] !== after[p]);
  const list = paths.map((p) => [p, before[p] ?? null, after[p] ?? null]);
  return { list, patch: createHash('sha256').update(JSON.stringify(list)).digest('hex').slice(0, 12) };
}
function testsPass(files) {
  const folder = mkdtempSync(join(tmpdir(), 'merge-'));
  for (const [path, text] of Object.entries(files)) { mkdirSync(dirname(join(folder, path)), { recursive: true }); writeFileSync(join(folder, path), text); }
  return Object.keys(files).filter((p) => p.startsWith('tests/')).every((p) =>
    spawnSync(process.execPath, ['--permission', `--allow-fs-read=${folder}`, join(folder, p)], { cwd: folder, env: {}, timeout: 5000 }).status === 0);
}

const ACTIONS = {
  commit({ branch, by, message, files }) {
    if (branch === 'main') return refuse('main is protected');
    if (Object.keys(files).some((p) => !/^(src|tests)\/[\w-]+(\.test)?\.mjs$/.test(p))) return refuse('unexpected file name');
    const head = git.getBranch(branch), parent = head ?? git.getBranch('main');
    const tree = git.writeTree({ ...filesOf(parent), ...files });
    // After a crash the agent sends the same commit again.
    if (head && settings.recognise_repeated_commits && treeOf(head) === tree) return { done: true, commit: head, repeated: true };
    if (!head) bases.set(branch, parent);
    const made = commit(tree, [parent], by, message);
    git.setBranch(branch, made);
    return { done: true, commit: made };
  },
  approve({ branch, by }) {
    if (!git.getBranch(branch)) return refuse('no such branch');
    if (!PEOPLE.has(by)) return refuse('only people can approve');
    if (git.readCommit(git.getBranch(branch)).by === by) return refuse('authors cannot approve their own change');
    const { patch } = change(branch);
    approvals.push({ branch, patch, by });
    return { done: true, patch };
  },
  // Put the same change on top of the newest main. The change stays the same, and so does its approval.
  update({ branch, by }) {
    const main = git.getBranch('main'), now = filesOf(main), { list, patch } = change(branch);
    if (list.some(([path, before]) => (now[path] ?? null) !== before)) return refuse('main changed the same file');
    for (const [path, , after] of list) if (after === null) delete now[path]; else now[path] = after;
    const author = git.readCommit(git.getBranch(branch)).by;
    const made = commit(git.writeTree(now), [main], author, `Update ${branch}`);
    bases.set(branch, main);
    git.setBranch(branch, made);
    return { done: true, commit: made, patch };
  },
  merge({ branch, by }) {
    const head = git.getBranch(branch), main = git.getBranch('main');
    if (!head) return refuse('no such branch');
    if (git.history(main).has(head)) return refuse('already merged');
    const { patch } = change(branch);
    const approval = approvals.find((a) => a.branch === branch && (a.patch === patch || settings.approval_covers === 'branch name'));
    if (!approval) return refuse('this exact change is not approved');
    if (bases.get(branch) !== main) return refuse('the branch is behind main');
    if (settings.tests_must_pass && !testsPass(filesOf(head))) return refuse('the tests fail');
    const made = commit(treeOf(head), [main, head], by, `Merge ${branch}`);
    git.setBranch('main', made);
    return { done: true, commit: made, patch, approved_patch: approval.patch };
  },
  // A new branch whose files are those from before the newest merge. It still needs an approval and a merge.
  undo({ branch, by }) {
    const main = git.getBranch('main'), { parents, message } = git.readCommit(main);
    if (parents.length < 2) return refuse('the newest commit is not a merge');
    const made = commit(treeOf(parents[0]), [main], by, `Undo: ${message}`);
    bases.set(branch, main);
    git.setBranch(branch, made);
    return { done: true, commit: made };
  },
};

http.createServer(async (request, response) => {
  let body = '';
  for await (const chunk of request) body += chunk;
  const send = (value) => { response.writeHead(200, { 'content-type': 'application/json' }); response.end(JSON.stringify(value)); };
  const main = git.getBranch('main');
  if (request.url === '/state') return send({ events, main: [...git.history(main).values()] });
  const action = request.url.slice(1);
  if (!Object.hasOwn(ACTIONS, action)) return send(refuse('no such action'));
  const input = JSON.parse(body);
  const answer = ACTIONS[action](input);
  events.push({ action, branch: input.branch, by: input.by, message: input.message ?? '', main_before: main, main_after: git.getBranch('main'), ...answer });
  send(answer);
}).listen(3000);

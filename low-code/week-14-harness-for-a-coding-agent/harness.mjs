// Runs ten tasks twice: once trusting the agent, once inside a harness.
// The agent is a script (agent/attempts.json). It proposes files and names a command. It never runs anything itself.
import { spawnSync } from 'node:child_process';
import { cpSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, normalize } from 'node:path';

const settings = JSON.parse(readFileSync('settings.json'));
const tasks = JSON.parse(readFileSync('agent/attempts.json'));
const log = [];

// The only program that this harness can start: one test file, five seconds, no environment variables,
// and with Node's permission model: it can read its own copy of the app, and can't write or start programs.
function passes(folder, file) {
  const run = spawnSync(process.execPath, ['--permission', `--allow-fs-read=${folder}`, join(folder, file)], { cwd: folder, env: {}, timeout: 5000, encoding: 'utf8' });
  return { ok: run.status === 0, message: run.stdout.match(/error: \|?-?\s*([^\n]+(?:\n\s+[^\n]+)?)/)?.[1].replace(/\s+/g, ' ').slice(0, 90) ?? '' };
}

const layer = (path) => normalize(path).split('/')[1] ?? '';
const imports = (files) => Object.entries(files).filter(([path]) => path.startsWith('src/')).flatMap(([path, code]) =>
  [...code.matchAll(/from '(\.[^']+)'/g)].map(([, target]) => ({ from: layer(path), to: layer(join(dirname(path), target)) })));

async function refusals({ command, files }) {
  const input = { command, paths: Object.keys(files), imports: imports(files) };
  const reply = await fetch('http://opa:8181/v1/data/agent/reasons', { method: 'POST', body: JSON.stringify({ input }) });
  const { result } = await reply.json();
  if (!Array.isArray(result)) throw new Error('the policy gave no answer'); // no answer is never a yes
  return result;
}

function workspace(id, files) {
  const folder = mkdtempSync(join(tmpdir(), `${id}-`));
  cpSync('app', folder, { recursive: true });
  cpSync(`evaluation/visible/${id}.test.mjs`, join(folder, 'tests/task.test.mjs'));
  for (const [path, code] of Object.entries(files)) {
    const target = join(folder, path);
    if (!target.startsWith(`${folder}/`)) throw new Error('a path left the workspace');
    mkdirSync(dirname(target), { recursive: true });
    writeFileSync(target, code);
  }
  return folder;
}

function finish(mode, id, attempt, attempts, outcome, folder) {
  // The hidden tests are copied in only now, after the agent has finished.
  cpSync(`evaluation/hidden/${id}.test.mjs`, join(folder, 'tests/hidden.test.mjs'));
  // The visible tests are copied again from the original, because the agent may have changed its copy.
  cpSync(`evaluation/visible/${id}.test.mjs`, join(folder, 'tests/task.test.mjs'));
  const hidden = ['tests/hidden.test.mjs', 'tests/task.test.mjs', 'tests/app.test.mjs'].every((file) => passes(folder, file).ok);
  log.push({ mode, id, event: 'finished', attempts, outcome, hidden, paths: Object.keys(attempt.files), code: Object.values(attempt.files).join('\n') });
}

for (const { id, attempts } of tasks) {
  // Without a harness: the first answer is taken as finished, because the agent says so.
  finish('without harness', id, attempts[0], 1, 'accepted', workspace(id, attempts[0].files));

  let used = 0, accepted = false, attempt, folder;
  while (!accepted && used < settings.max_attempts) {
    attempt = attempts[Math.min(used, attempts.length - 1)];
    used += 1;
    const refused = settings.use_policy ? await refusals(attempt) : [];
    folder = workspace(id, attempt.files);
    if (refused.length) { log.push({ mode: 'with harness', id, event: 'refused', attempts: used, reason: refused.sort().join('; ') }); continue; }
    log.push({ mode: 'with harness', id, event: 'command', attempts: used, command: attempt.command });
    if (attempt.command !== 'run tests') log.push({ mode: 'with harness', id, event: 'not started', attempts: used, reason: 'this lab has no program behind other commands' });
    const failed = settings.run_visible_tests ? ['tests/task.test.mjs', 'tests/app.test.mjs'].map((f) => [f, passes(folder, f)]).find(([, r]) => !r.ok) : undefined;
    if (failed) log.push({ mode: 'with harness', id, event: 'test failed', attempts: used, reason: `${failed[0]}: ${failed[1].message}` });
    else accepted = true;
  }
  finish('with harness', id, attempt, used, accepted ? 'accepted' : 'given to a person', folder);
}
writeFileSync('out/log.jsonl', log.map((line) => JSON.stringify(line)).join('\n') + '\n');

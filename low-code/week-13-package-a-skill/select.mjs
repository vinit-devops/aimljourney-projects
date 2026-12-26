// A simple stand-in for a model: it picks the skill whose description shares the most words with the request.
// It records which files it opened, because that is what progressive disclosure is about.
import { readFileSync, readdirSync, existsSync, writeFileSync } from 'node:fs';
import { check } from './skills/expense-check/scripts/check.mjs';

const { words_that_must_match } = JSON.parse(readFileSync('settings.json'));
const rows = (file) => {
  const [head, ...lines] = readFileSync(file, 'utf8').trim().split('\n').map((line) => line.split(','));
  return lines.map((line) => Object.fromEntries(head.map((name, i) => [name, line[i]])));
};
const csv = (file, items) => writeFileSync(file, [Object.keys(items[0]), ...items.map(Object.values)].map((line) => line.map((v) => `"${v}"`).join(',')).join('\n') + '\n');
const tokens = (text) => Math.ceil(text.length / 4); // an estimate
const COMMON = new Set('when what whether someone asks about needed needs wants'.split(' '));
const words = (text) => new Set((text.toLowerCase().match(/[a-z]{3,}/g) ?? []).filter((w) => !COMMON.has(w) && !/^(the|and|for|use|can|who|why|this|from)$/.test(w)).map((w) => w.replace(/(ed|s)$/, '')));

const skills = readdirSync('skills').sort().map((folder) => {
  const text = readFileSync(`skills/${folder}/SKILL.md`, 'utf8');
  const [, front, body] = text.match(/^---\n([\s\S]*?)\n---\n([\s\S]*)$/) ?? [, '', ''];
  const field = (name) => front.match(new RegExp(`^${name}: (.+)$`, 'm'))?.[1] ?? '';
  const name = field('name'), description = field('description');
  const problem = name !== folder ? 'name differs from folder' : !/^[a-z0-9]+(-[a-z0-9]+)*$/.test(name) || name.length > 64 ? 'bad name'
    : !description || description.length > 1024 ? 'bad description' : body.split('\n').length > 500 ? 'too long'
    : (body.match(/(references|scripts)\/[\w.-]+/g) ?? []).some((f) => !existsSync(`skills/${folder}/${f}`)) ? 'mentions a missing file' : '';
  const references = Object.fromEntries(readdirSync(`skills/${folder}/references`).map((f) => [f, tokens(readFileSync(`skills/${folder}/references/${f}`, 'utf8'))]));
  return { name, description, problem, start: tokens(name + description), body: tokens(body), references };
});
csv('out/skills.csv', skills.map(({ name, problem, start, body, references }) => ({ name, problem, start, body, references: Object.values(references).reduce((a, b) => a + b, 0) })));

const start = skills.reduce((sum, s) => sum + s.start, 0);
csv('out/selection.csv', rows('fixtures/requests.csv').map(({ id, request, right_skill, reference_needed }) => {
  const asked = words(request);
  const scores = skills.map((s) => ({ s, shared: [...words(s.description)].filter((w) => asked.has(w)) })).sort((a, b) => b.shared.length - a.shared.length);
  const [best, next] = scores;
  const picked = best.shared.length < words_that_must_match ? 'none' : best.shared.length === next.shared.length ? 'ask' : best.s.name;
  const skill = picked === best.s.name ? best.s : null;
  return { id, right_skill, picked, shared_words: best.shared.join(' '), tokens: start + (skill?.body ?? 0) + (skill?.references[reference_needed] ?? 0) };
}));

// The same rule, called directly.
csv('out/direct.csv', rows('fixtures/expenses.csv').map(({ id, category, amount, receipt, receipt_when_asked }) => {
  const ask = (value) => check({ category, amount: Number(amount), receipt: value === '' ? undefined : value === 'yes' });
  const first = ask(receipt), last = first.missing ? ask(receipt_when_asked) : first;
  return { id, missing: first.missing ?? '', allowed: last.allowed, reason: last.reason };
}));

import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const eccRoot = path.join(root, 'app', 'skills', 'ecc');
const coreRoot = path.join(root, 'app', 'skills', 'core');
const outputRoot = path.join(root, 'frontend', 'public', 'ecc');
const maxBytes = 64 * 1024;
const safeName = /^[a-z0-9][a-z0-9._-]*$/i;
const entries = [];

async function collectFlat(category, directory) {
  async function walk(current, prefix = '') {
    let names;
    try { names = await fs.readdir(current, { withFileTypes: true }); }
    catch (error) { if (error.code === 'ENOENT') return; throw error; }
    for (const entry of names) {
      if (entry.name.startsWith('.') || !safeName.test(entry.name.replace(/\.md$/i, ''))) continue;
      const source = path.join(current, entry.name);
      if (entry.isDirectory()) {
        await walk(source, prefix ? prefix + '/' + entry.name : entry.name);
        continue;
      }
      if (!entry.isFile() || !entry.name.toLowerCase().endsWith('.md')) continue;
      const base = entry.name.slice(0, -3);
      const name = prefix ? prefix + '/' + base : base;
      if (name.split('/').every((part) => safeName.test(part))) await copyDocument(category, name, source);
    }
  }
  await walk(directory);
}

async function collectSkills(category, directory) {
  let names;
  try { names = await fs.readdir(directory, { withFileTypes: true }); }
  catch (error) { if (error.code === 'ENOENT') return; throw error; }
  for (const entry of names) {
    if (!entry.isDirectory() || !safeName.test(entry.name)) continue;
    await copyDocument(category, entry.name, path.join(directory, entry.name, 'SKILL.md'));
  }
}

async function copyDocument(category, name, source) {
  let stat;
  try { stat = await fs.lstat(source); }
  catch (error) { if (error.code === 'ENOENT') return; throw error; }
  if (!stat.isFile() || stat.isSymbolicLink() || stat.size <= 0 || stat.size > maxBytes) return;
  const content = await fs.readFile(source, 'utf8');
  if (!content.trim()) return;
  const relative = category + '/' + name + '.md';
  const destination = path.join(outputRoot, 'content', relative);
  await fs.mkdir(path.dirname(destination), { recursive: true });
  await fs.writeFile(destination, content, 'utf8');
  const summary = content.replace(/^---[\s\S]*?---\s*/, '').split(/\r?\n/).filter((line) => line.trim() && !line.trim().startsWith('#')).slice(0, 3).join(' ').replace(/\s+/g, ' ').slice(0, 240);
  entries.push({ category, name, bytes: stat.size, url: '/ecc/content/' + relative, description: summary });
}

await fs.rm(outputRoot, { recursive: true, force: true });
await fs.mkdir(outputRoot, { recursive: true });
await collectSkills('skills', path.join(eccRoot, 'skills'));
await collectFlat('commands', path.join(eccRoot, 'commands'));
await collectFlat('agents', path.join(eccRoot, 'agents'));
await collectFlat('rules', path.join(eccRoot, 'rules'));
await collectSkills('core', coreRoot);

const counts = Object.fromEntries(['skills', 'commands', 'agents', 'rules', 'core'].map((category) => [
  category,
  entries.filter((entry) => entry.category === category).length,
]));
if (counts.skills < 200 || counts.commands < 50 || counts.agents < 50 || counts.rules < 50 || counts.core < 4) {
  throw new Error('ECC bundle is incomplete: ' + JSON.stringify(counts) + '. Initialize the pinned ECC submodule before building.');
}
entries.sort((a, b) => a.category.localeCompare(b.category) || a.name.localeCompare(b.name));
await fs.writeFile(path.join(outputRoot, 'index.json'), JSON.stringify({
  version: 1,
  source: 'ECC pinned git submodule + OpenUltron core references',
  count: entries.length,
  entries,
}, null, 2) + '\n', 'utf8');
console.log('Prepared ' + entries.length + ' ECC documents: ' + JSON.stringify(counts) + '.');

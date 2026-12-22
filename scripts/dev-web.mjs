import path from 'node:path';
import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const frontend = path.join(root, 'frontend');
const env = { ...process.env, OPENJARVIS_VITE_PROXY_TARGET: process.env.OPENJARVIS_VITE_PROXY_TARGET || 'http://127.0.0.1:8000' };
const isWindows = process.platform === 'win32';
const npm = isWindows ? 'npm.cmd' : 'npm';
const children = [];
let stopping = false;

function stopAll(code = 0) {
  if (stopping) return;
  stopping = true;
  process.exitCode = code;
  for (const child of children) if (child.exitCode === null && !child.killed) child.kill('SIGTERM');
  const forceExit = setTimeout(() => process.exit(code), 4000);
  forceExit.unref();
}

function start(name, command, args, cwd) {
  const child = spawn(command, args, { cwd, env, stdio: 'inherit', shell: isWindows && command.endsWith('.cmd') });
  children.push(child);
  child.once('error', (error) => { process.stderr.write('[' + name + '] ' + error.message + '\n'); stopAll(1); });
  child.once('exit', (code) => {
    if (!stopping) {
      process.stderr.write('[' + name + '] exited (' + (code ?? 'signal') + '); stopping web preview.\n');
      stopAll(code ?? 1);
    }
  });
  return child;
}

process.on('SIGINT', () => stopAll(0));
process.on('SIGTERM', () => stopAll(0));
process.stdout.write('OpenUltron web preview: http://127.0.0.1:5173\nBackend API: http://127.0.0.1:8000\nPress Ctrl+C to stop both processes.\n');

start('backend', 'uv', [
  'run', '--extra', 'server', '--extra', 'inference-cloud',
  'ultron', 'serve', '--host', '127.0.0.1', '--port', '8000',
], root);
start('frontend', npm, ['run', 'dev', '--', '--host', '127.0.0.1'], frontend);

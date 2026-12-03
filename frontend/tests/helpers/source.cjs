// Shared helpers for the node:test suites.
//
// `readSource` is how UI tests look at component code. A page is read together with the files in its
// `_components/` and `hooks/` folders (plan 6.5), so moving JSX out of a page into a child component
// keeps the test green as long as the behaviour it checks is still there.
const fs = require('node:fs');
const path = require('node:path');
const ts = require('typescript');

const ROOT = path.join(__dirname, '..', '..');

function filesUnder(dir) {
  if (!fs.existsSync(dir)) return [];
  const out = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) out.push(...filesUnder(full));
    else if (/\.(ts|tsx)$/.test(entry.name)) out.push(full);
  }
  return out;
}

/** Source of `relativePath` (from the frontend root): a file, every file of a folder, or a page.tsx plus its
 * _components/ and hooks/ files. */
function readSource(relativePath) {
  const file = path.join(ROOT, relativePath);
  if (fs.statSync(file).isDirectory()) return filesUnder(file).map(f => fs.readFileSync(f, 'utf8')).join('\n');
  const parts = [fs.readFileSync(file, 'utf8')];
  if (path.basename(file) === 'page.tsx') {
    const dir = path.dirname(file);
    for (const extra of [...filesUnder(path.join(dir, '_components')), ...filesUnder(path.join(dir, 'hooks'))]) {
      parts.push(fs.readFileSync(extra, 'utf8'));
    }
  }
  return parts.join('\n');
}

/** Transpile a TypeScript module and return its exports (pure helpers only: no JSX, no imports of .tsx). */
function loadTs(relativePath) {
  const filename = path.join(ROOT, relativePath);
  const output = ts.transpileModule(fs.readFileSync(filename, 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
    fileName: filename,
  }).outputText;
  const loaded = { exports: {} };
  new Function('module', 'exports', 'require', output)(loaded, loaded.exports, require);
  return loaded.exports;
}

module.exports = { ROOT, readSource, loadTs };

// Helper for the JavaScript tests: run editor/js modules the way editor/build.py puts them in the page.
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import vm from 'node:vm';

const IMPORT_LINE = /^import\s+(?:\{[^}]*\}\s+from\s+)?'\.\/[a-z0-9-]+\.js';[ \t]*$/gm;
const MODULE_NAME = /^[a-z0-9-]+\.js$/;

/** The path of editor/js/<name>. */
const modulePath = (name) => fileURLToPath(new URL(`../../editor/js/${name}`, import.meta.url));

/**
 * The code of editor/js/<name> without its import lines and `export` keywords, as editor/build.py joins it into
 * the page. Each line stays on its line number (an import becomes empty lines), so coverage points at the file.
 */
export function editorSource(name) {
  return readFileSync(modulePath(name), 'utf8')
    .replace(IMPORT_LINE, (line) => '\n'.repeat(line.split('\n').length - 1))
    .replace(/^export (?=(?:async function|function|class|const|let) )/gm, '');
}

/**
 * Run PARTS in the vm CONTEXT, in order, sharing one top-level scope as in the page. A part is the name of an
 * editor/js module ('html.js'), [name, change] to run the module's code through change(code) first, or code
 * (stubs, or `this.api = {...}` to hand functions to the test). Modules run as their own files, so
 * `node --test --experimental-test-coverage` counts their lines.
 */
export function runEditorCode(context, parts) {
  for (const part of parts) {
    const [name, change] = Array.isArray(part) ? part : [part, null];
    if (MODULE_NAME.test(name)) {
      const code = change ? change(editorSource(name)) : editorSource(name);
      new vm.Script(code, { filename: modulePath(name) }).runInContext(context);
    } else {
      vm.runInContext(name, context);
    }
  }
}

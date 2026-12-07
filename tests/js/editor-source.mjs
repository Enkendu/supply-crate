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
 * the page. They become spaces, so every character keeps its place: coverage maps it back to the file by position.
 */
export function editorSource(name) {
  return readFileSync(modulePath(name), 'utf8')
    .replace(IMPORT_LINE, (line) => line.replace(/[^\n]/g, ' '))
    .replace(/^export (?=(?:async function|function|class|const|let) )/gm, '       ');
}

/**
 * Under mutation testing (npm run test:mutation), hand the vm CONTEXT the test process's mutation state, so the
 * changed code in it knows which change is switched on and reports what it ran. Does nothing otherwise.
 */
function shareMutationState(context) {
  const state = globalThis.__stryker__;
  if (!state || context.__stryker__) return;
  state.activeMutant ??= process.env.__STRYKER_ACTIVE_MUTANT__;
  context.__stryker__ = state;
}

/**
 * Run PARTS in the vm CONTEXT, in order, sharing one top-level scope as in the page. A part is the name of an
 * editor/js module ('html.js'), [name, change] to run the module's code through change(code) first, or code
 * (stubs, or `this.api = {...}` to hand functions to the test). Modules run as their own files, so
 * `node --test --experimental-test-coverage` counts their lines.
 */
export function runEditorCode(context, parts) {
  shareMutationState(context);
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

const IMPORT_FROM = /^import\s+(?:\{[^}]*\}\s+from\s+)?'\.\/([a-z0-9-]+\.js)';/gm;

/** The modules startup.js needs, each after the modules it imports (depth first, as editor/build.py does). */
export function moduleOrder() {
  const order = [];
  const seen = new Set();
  const visit = (name) => {
    if (seen.has(name)) return;
    seen.add(name);
    for (const m of readFileSync(modulePath(name), 'utf8').matchAll(IMPORT_FROM)) visit(m[1]);
    order.push(name);
  };
  visit('startup.js');
  return order;
}

/** The settings list as editor/build.py puts it in the page (read from the built page). */
function builtCatalog() {
  const page = readFileSync(fileURLToPath(new URL('../../ark-settings-editor.html', import.meta.url)), 'utf8');
  const start = page.indexOf('const CATALOG = ') + 'const CATALOG = '.length;
  return page.slice(start, page.indexOf(';\n', start));
}

/**
 * The parts for runEditorCode that make the whole page: every module in build order, the settings list filled in
 * as editor/build.py does it; startup.js (which starts the page) only when asked.
 */
export function pageModules({ withStartup = false } = {}) {
  // Added right after constants.js, not into it, so its code keeps its place for the coverage report.
  const fillCatalog = `CATALOG.push(...${builtCatalog()});`;
  return moduleOrder()
    .filter((name) => withStartup || name !== 'startup.js')
    .flatMap((name) => (name === 'constants.js' ? [name, fillCatalog] : [name]));
}

/**
 * A vm context with every module but startup.js loaded (so nothing runs), as one page: the modules' top-level names
 * are shared, and run(code) evaluates code among them. GLOBALS are put in the context first; timers do nothing.
 * @returns {{ page: object, run: (code: string) => any }}
 */
export function loadPage(globals = {}) {
  const page = vm.createContext({ setTimeout: () => 0, clearTimeout: () => {}, setInterval: () => 0, ...globals });
  page.window = page;
  runEditorCode(page, pageModules());
  return { page, run: (code) => vm.runInContext(code, page) };
}

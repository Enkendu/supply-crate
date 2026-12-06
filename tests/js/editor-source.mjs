// Helper for the JavaScript tests: an editor/js module's code the way editor/build.py puts it in the page.
import { readFileSync } from 'node:fs';

/**
 * The code of editor/js/<name> without its import lines and `export` keywords, as editor/build.py joins it into
 * the page. Tests join the modules they need (and stubs for the rest) and run them in a node:vm context.
 */
export function editorSource(name) {
  return readFileSync(new URL(`../../editor/js/${name}`, import.meta.url), 'utf8')
    .replace(/^import\s+(?:\{[^}]*\}\s+from\s+)?'\.\/[a-z0-9-]+\.js';[ \t]*\n?/gm, '')
    .replace(/^export (?=(?:async function|function|class|const|let) )/gm, '');
}

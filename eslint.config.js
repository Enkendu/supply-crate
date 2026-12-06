// ESLint settings (development only; `npx eslint editor`).
//
// editor/build.py joins the files in editor/js/ into one <script> block, so they share one scope: a function
// declared in one file is called from another. ESLint checks each file on its own, so the names every file
// declares at the top level are given to all of them as globals.
import fs from 'node:fs';
import path from 'node:path';
import js from '@eslint/js';
import * as espree from 'espree';
import globals from 'globals';

const JS_DIR = 'editor/js';

/** The names declared at the top level of every file in editor/js/, as ESLint globals. */
function sharedNames() {
  const names = {};
  for (const file of fs.readdirSync(JS_DIR)) {
    const text = fs.readFileSync(path.join(JS_DIR, file), 'utf8');
    for (const node of espree.parse(text, { ecmaVersion: 2022, sourceType: 'script' }).body) {
      if (node.type === 'VariableDeclaration') {
        for (const d of node.declarations) if (d.id.type === 'Identifier') names[d.id.name] = 'writable';
      } else if ((node.type === 'FunctionDeclaration' || node.type === 'ClassDeclaration') && node.id) {
        names[node.id.name] = 'writable';
      }
    }
  }
  return names;
}

export default [
  js.configs.recommended,
  {
    files: ['editor/js/**/*.js'],
    languageOptions: {
      ecmaVersion: 2022,
      sourceType: 'script',
      globals: { ...globals.browser, ...sharedNames() },
    },
    rules: {
      // Top-level names are used by the other files; only unused local names are mistakes.
      'no-unused-vars': ['error', { vars: 'local', args: 'after-used', caughtErrors: 'none' }],
      // A file may not redeclare what another file declares, but its own declaration is not a clash.
      'no-redeclare': ['error', { builtinGlobals: false }],
      // HTML goes in through setHtml(el, html`...`) only (editor/js/html.js), so every value is escaped.
      'no-restricted-syntax': [
        'error',
        {
          selector: 'AssignmentExpression > MemberExpression.left[property.name=/^(innerHTML|outerHTML)$/]',
          message: 'Use setHtml(el, html`...`): it escapes every value.',
        },
        {
          selector: "CallExpression[callee.property.name='insertAdjacentHTML']",
          message: 'Use setHtml(el, html`...`): it escapes every value.',
        },
      ],
    },
  },
  {
    files: ['eslint.config.js', 'tests/js/**/*.mjs'],
    languageOptions: { sourceType: 'module', globals: globals.node },
  },
];

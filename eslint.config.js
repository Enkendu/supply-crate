// ESLint settings (development only; `npx eslint editor`).
//
// The files in editor/js/ are ES modules: each one imports what it uses from the others (editor/build.py joins
// them into the single page).
import js from '@eslint/js';
import globals from 'globals';

// HTML goes in through setHtml(el, html`...`) only (editor/js/html.js), so every value is escaped.
const SAFE_HTML = [
  {
    selector: 'AssignmentExpression > MemberExpression.left[property.name=/^(innerHTML|outerHTML)$/]',
    message: 'Use setHtml(el, html`...`): it escapes every value.',
  },
  {
    selector: "CallExpression[callee.property.name='insertAdjacentHTML']",
    message: 'Use setHtml(el, html`...`): it escapes every value.',
  },
];

export default [
  js.configs.recommended,
  {
    files: ['editor/js/**/*.js'],
    languageOptions: {
      ecmaVersion: 2022,
      sourceType: 'module',
      globals: globals.browser,
    },
    rules: {
      'no-unused-vars': ['error', { args: 'after-used', caughtErrors: 'none' }],
      'no-restricted-syntax': ['error', ...SAFE_HTML],
    },
  },
  {
    // Only the entry module runs code when it loads; the others only declare things (and export init functions
    // that startup.js calls), so the order the browser loads them in can't matter.
    files: ['editor/js/**/*.js'],
    ignores: ['editor/js/startup.js'],
    rules: {
      'no-restricted-syntax': [
        'error',
        ...SAFE_HTML,
        {
          selector:
            'Program > :not(ImportDeclaration, ExportNamedDeclaration, FunctionDeclaration, ClassDeclaration, VariableDeclaration)',
          message: 'Only startup.js runs code when it loads: put this in an init function that startup.js calls.',
        },
      ],
    },
  },
  {
    files: ['eslint.config.js', 'tests/js/**/*.mjs'],
    languageOptions: { sourceType: 'module', globals: globals.node },
  },
];

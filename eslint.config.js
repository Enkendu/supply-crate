// ESLint settings (development only; `npx eslint editor`).
//
// The files in editor/js/ are ES modules: each one imports what it uses from the others (editor/build.py joins
// them into the single page).
import js from '@eslint/js';
import globals from 'globals';

// Rules for the page's modules. HTML goes in through setHtml(el, html`...`) only (editor/js/html.js), so
// every value is escaped.
const PAGE_RULES = [
  {
    selector: 'AssignmentExpression > MemberExpression.left[property.name=/^(innerHTML|outerHTML)$/]',
    message: 'Use setHtml(el, html`...`): it escapes every value.',
  },
  {
    selector: "CallExpression[callee.property.name='insertAdjacentHTML']",
    message: 'Use setHtml(el, html`...`): it escapes every value.',
  },
  // Looks come from classes in style.css, not inline styles.
  {
    selector: 'TemplateElement[value.raw=/\\sstyle=/]',
    message: 'Use a class from style.css instead of an inline style.',
  },
  // Elements are found with $ and $$ (editor/js/state.js), which the type check knows.
  {
    selector: 'CallExpression[callee.property.name=/^querySelector(All)?$/]',
    message: 'Use $(selector, root) or $$(selector, root) from state.js.',
  },
  // An on... handler that returns false cancels the event: `el.onkeydown = (e) => e.key === 'Enter' && save()`
  // returns false for every other key, so nothing can be typed in the box.
  {
    selector:
      'AssignmentExpression[left.property.name=/^on/] > ArrowFunctionExpression.right > :matches(LogicalExpression, BinaryExpression, UnaryExpression).body',
    message:
      'Give the handler a block body ({ if (...) ... }): returning false from an on... handler cancels the event.',
  },
];

export default [
  // Copies made by the mutation tests (scripts/mutation-python.sh, StrykerJS).
  { ignores: ['mutants/', '.stryker-tmp/', 'reports/'] },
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
      'no-restricted-syntax': ['error', ...PAGE_RULES],
      // The page asks with its own dialog (dialog.js: askToConfirm, askForText, showTextToCopy).
      'no-alert': 'error',
      // Short, simple functions, the same limits as the Python code (ruff C901, PLR0912/0915 and
      // tests/test_function_length.py): split a long one into named steps.
      complexity: ['error', 10],
      'max-lines-per-function': ['error', { max: 60, skipBlankLines: true, skipComments: true }],
      'max-depth': ['error', 4],
      'max-params': ['error', 4],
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
        ...PAGE_RULES,
        {
          selector:
            'Program > :not(ImportDeclaration, ExportNamedDeclaration, FunctionDeclaration, ClassDeclaration, VariableDeclaration)',
          message: 'Only startup.js runs code when it loads: put this in an init function that startup.js calls.',
        },
      ],
    },
  },
  {
    files: ['eslint.config.js', 'tests/js/**/*.mjs', 'tests/browser/**/*.mjs'],
    languageOptions: { sourceType: 'module', globals: globals.node },
  },
  {
    // The browser test runs some of its code inside the page (page.evaluate).
    files: ['tests/browser/**/*.mjs'],
    languageOptions: { globals: { ...globals.node, ...globals.browser } },
  },
];

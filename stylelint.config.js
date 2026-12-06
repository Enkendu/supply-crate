// Stylelint settings (development only; `npx stylelint editor/style.css`).
export default {
  extends: 'stylelint-config-standard',
  rules: {
    // Off: the rules are grouped by page, and moving them to satisfy this could change which rule wins.
    'no-descending-specificity': null,
  },
};

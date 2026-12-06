// Stylelint settings (development only; `npx stylelint editor/style.css`).
export default {
  extends: 'stylelint-config-standard',
  rules: {
    // Off: the rules are grouped by page, and moving them to satisfy this could change which rule wins.
    'no-descending-specificity': null,
    // Colours, spacing and corner radii come from the custom properties in :root (style.css), which is the only
    // place with colour values (its block turns color-no-hex off).
    'color-no-hex': true,
    'color-named': 'never',
    'declaration-property-value-disallowed-list': {
      '/^(margin|padding|gap|row-gap|column-gap)/': ['/\\d(px|em|rem|%)/'],
      'border-radius': ['/\\d(px|em|rem|%)/'],
    },
    'declaration-no-important': true,
    // One naming pattern: lowercase words joined by hyphens (the standard config's default, stated here).
    'selector-class-pattern': ['^[a-z][a-z0-9]*(-[a-z0-9]+)*$', { message: 'Class names are kebab-case' }],
  },
};

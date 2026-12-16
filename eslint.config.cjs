'use strict';

// Flat-config port of the former .eslintrc.cjs (eslint@8), which ESLint 9+
// no longer reads. Scope: hooks/*.js via the hooks/pre-commit lint gate.

const nodeGlobals = Object.fromEntries([
  'AbortController',
  'AbortSignal',
  'Buffer',
  'URL',
  'URLSearchParams',
  'TextDecoder',
  'TextEncoder',
  '__dirname',
  '__filename',
  'clearImmediate',
  'clearInterval',
  'clearTimeout',
  'console',
  'fetch',
  'global',
  'performance',
  'process',
  'queueMicrotask',
  'setImmediate',
  'setInterval',
  'setTimeout',
  'structuredClone',
].map((name) => [name, 'readonly']));

module.exports = [
  {
    ignores: [
      'content/**',
      'docs/**',
      'scripts/**',
      '.claude/**',
      '.codex/**',
      '.cursor/**',
      '.gemini/**',
      '.kimi/**',
      '.opencode/**',
      '.pi/**',
      '.omp/**',
      '.hermes/**',
      '.openclaw/**',
      'evals/**',
      'node_modules/**',
      'hooks/tests/**',
      'hooks/**/*.test.js',
    ],
  },
  {
    files: ['**/*.js', '**/*.cjs'],
    languageOptions: {
      ecmaVersion: 2022,
      sourceType: 'commonjs',
      globals: nodeGlobals,
    },
    rules: {
      'no-undef': 'error',
      'no-unused-vars': ['warn', { args: 'after-used', ignoreRestSiblings: true, caughtErrors: 'none' }],
      'no-console': 'off',
      'strict': ['error', 'global'],
    },
  },
];

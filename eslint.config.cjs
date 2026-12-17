'use strict';

const globals = require('globals');

// Lints hooks/*.js for the hooks/pre-commit gate.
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
      globals: { ...globals.node, ...globals.es2021 },
    },
    rules: {
      'no-undef': 'error',
      'no-unused-vars': ['warn', { args: 'after-used', ignoreRestSiblings: true, caughtErrors: 'none' }],
      'no-console': 'off',
      'strict': ['error', 'global'],
    },
  },
];

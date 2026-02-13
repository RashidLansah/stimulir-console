import js from '@eslint/js'
import globals from 'globals'
import reactHooks from 'eslint-plugin-react-hooks'
import reactRefresh from 'eslint-plugin-react-refresh'
import tseslint from 'typescript-eslint'
import { defineConfig, globalIgnores } from 'eslint/config'

export default defineConfig([
  // Keep CI unblocked while the codebase is still being hardened. Treat most rules as warnings.
  // We still keep linting enabled so we can incrementally raise strictness over time.
  globalIgnores(['dist', 'coverage']),
  {
    files: ['**/*.{ts,tsx}'],
    extends: [
      js.configs.recommended,
      tseslint.configs.recommended,
      reactHooks.configs.flat.recommended,
      reactRefresh.configs.vite,
    ],
    languageOptions: {
      ecmaVersion: 2020,
      globals: globals.browser,
    },
    rules: {
      // Too noisy for current repo state; re-enable once types are tightened.
      '@typescript-eslint/no-explicit-any': 'off',
      '@typescript-eslint/no-empty-object-type': 'off',
      '@typescript-eslint/no-require-imports': 'off',
      '@typescript-eslint/ban-ts-comment': 'off',

      // Prefer warning-level for large codebase; fix incrementally.
      '@typescript-eslint/no-unused-vars': ['warn', { argsIgnorePattern: '^_', varsIgnorePattern: '^_' }],

      // React Hooks checks are valuable, but we can't block deploys on legacy violations yet.
      'react-hooks/rules-of-hooks': 'warn',
      'react-hooks/exhaustive-deps': 'warn',
      'react-hooks/static-components': 'off',
      'react-hooks/preserve-manual-memoization': 'off',
      'react-hooks/set-state-in-effect': 'off',
      'react-hooks/immutability': 'off',

      // Legacy test helpers currently trip this.
      'no-constant-binary-expression': 'off',
      'no-case-declarations': 'off',
      'no-control-regex': 'off',
      'no-empty': 'off',

      // Vite HMR is useful in dev, but this rule is too strict for current file structure.
      'react-refresh/only-export-components': 'off',
    },
  },
])

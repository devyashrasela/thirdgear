import globals from 'globals'
import react from 'eslint-plugin-react'

export default [
  { ignores: ['dist/**', '.vite/**', 'test-results/**', 'playwright-report/**'] },
  {
    files: ['**/*.{js,jsx}'],
    languageOptions: {
      parserOptions: { ecmaFeatures: { jsx: true } },
      globals: { ...globals.browser, ...globals.node },
    },
    plugins: { react },
    rules: {
      'no-undef': 'error',
      'no-unreachable': 'error',
      'react/jsx-no-undef': 'error',
    },
  },
]

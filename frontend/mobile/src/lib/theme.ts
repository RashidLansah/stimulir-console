// Shared theme tokens for the Expo mobile shell.
// Keep this aligned with the web "finance-ops-theme" (frontend/desktop/src/index.css).

export const colors = {
  // Web: --background: 30 25% 98%
  background: '#fbfaf8',
  // Web: --foreground: 222.2 84% 4.9%
  foreground: '#0f172a',

  // Web: --card: 0 0% 100%
  card: '#ffffff',
  // Web: --border: 30 10% 90%
  border: '#e8e1d9',

  // Web: --secondary / --muted: 30 18% 96%
  secondary: '#f5f1ec',
  mutedForeground: '#6b7280',

  // Web: --primary: 28 41% 63% (brand tan)
  primary: '#c9a07a',
  primaryForeground: '#ffffff',
  // Web: --accent: 28 30% 95%
  accent: '#f7efe6',

  destructive: '#dc2626',
  destructiveSoft: 'rgba(220, 38, 38, 0.10)',
} as const;

// Auth screens intentionally match the web login page (lighter, cooler neutrals)
// rather than the in-app ops shell theme.
export const authColors = {
  pageBg: '#f1f5f9',
  card: '#ffffff',
  border: '#e2e8f0',
  text: '#0f172a',
  muted: '#64748b',
  inputBg: '#f8fafc',
  primary: '#0f172a',
  primaryText: '#ffffff',
  link: '#0f172a',
  danger: '#dc2626',
  dangerSoft: 'rgba(220, 38, 38, 0.08)',
} as const;

export const radii = {
  sm: 10,
  md: 14,
  lg: 18,
  xl: 22,
} as const;

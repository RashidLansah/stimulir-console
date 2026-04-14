// Shared native tokens for iOS parity work.
// Keep these aligned with web mobile shell + Figma variants.

export const colors = {
  // Core surfaces
  background: '#fcfaf8',
  foreground: '#020817',
  card: '#ffffff',
  border: '#e8e2dc',
  borderSoft: '#efe7e0',
  secondary: '#f7f3ef',
  secondarySoft: 'rgba(247,243,239,0.72)',
  cardSoft: 'rgba(247,243,239,0.52)',
  cardMuted: '#f8f4f1',
  mutedForeground: '#757575',
  mutedForegroundSoft: 'rgba(117,117,117,0.7)',

  // Brand
  primary: '#c79e7a',
  primaryForeground: '#ffffff',
  accent: '#f6f2ee',
  adapterAccent: '#ffb700',

  // Task action tones
  success: '#008236',
  successStrong: '#00c950',
  successSoft: '#ecfdf5',
  successHighlight: '#dcfce7',
  successBorder: '#a4f4cf',
  warning: '#894b00',
  warningSoft: '#fef9c2',
  warningBorder: '#fff085',
  info: '#0f172a',
  infoSoft: '#f6f2ee',
  infoBorder: 'rgba(117,117,117,0.18)',
  reject: '#c10007',
  rejectSoft: '#fef2f2',
  rejectBorder: '#ffc9c9',

  destructive: '#dc2626',
  destructiveSoft: 'rgba(220, 38, 38, 0.10)',
  overlaySoft: 'rgba(0,0,0,0.2)',
  overlay: 'rgba(2,8,23,0.45)',
} as const;

export const spacing = {
  xxs: 2,
  xs: 4,
  sm: 8,
  md: 12,
  lg: 16,
  xl: 20,
  xxl: 24,
} as const;

export const radii = {
  xs: 8,
  sm: 12,
  md: 12,
  lg: 16,
  xl: 24,
  pill: 999,
} as const;

export const typography = {
  h1: { fontSize: 30, lineHeight: 36, fontWeight: '700' as const },
  h2: { fontSize: 24, lineHeight: 32, fontWeight: '700' as const },
  h3: { fontSize: 20, lineHeight: 28, fontWeight: '600' as const },
  body: { fontSize: 14, lineHeight: 20, fontWeight: '500' as const },
  bodyStrong: { fontSize: 14, lineHeight: 20, fontWeight: '600' as const },
  caption: { fontSize: 12, lineHeight: 16, fontWeight: '600' as const },
  mono: { fontSize: 12, lineHeight: 16, fontWeight: '400' as const },
} as const;

export const elevation = {
  card: {
    shadowColor: '#000',
    shadowOpacity: 0.1,
    shadowRadius: 3,
    shadowOffset: { width: 0, height: 1 },
    elevation: 1,
  },
} as const;

export const mobileMetrics = {
  headerControlHeight: 42,
  segmentedControlHeight: 40,
  segmentedIconButtonWidth: 36,
  statusPillHeight: 34,
  taskCardRadius: 16,
  actionButtonHeight: 72,
  bottomTabsHeight: 74,
} as const;

// Auth screens intentionally use cooler neutrals than the in-app ops shell.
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

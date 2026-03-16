import { useEffect, useState } from 'react';

export type DesktopHeaderDensity = 'roomy' | 'compact' | 'dense';
export type DesktopMonthLabelMode = 'full' | 'short' | 'initial' | 'icon';

interface DesktopHeaderLayout {
  density: DesktopHeaderDensity;
  isStacked: boolean;
  showSeparators: boolean;
  allowWrap: boolean;
  compactStatusPills: boolean;
  iconOnlyFilters: boolean;
  hideIdentitySubtitle: boolean;
  monthLabelMode: DesktopMonthLabelMode;
  iconOnlyPrimaryModes: boolean;
  iconOnlyGovernModes: boolean;
  width: number;
}

const DEFAULT_DESKTOP_WIDTH = 1720;

export function useDesktopHeaderLayout(mode: 'chat' | 'govern'): DesktopHeaderLayout {
  const [width, setWidth] = useState(() => {
    if (typeof window === 'undefined') return DEFAULT_DESKTOP_WIDTH;
    return window.innerWidth;
  });

  useEffect(() => {
    if (typeof window === 'undefined') return;

    const update = () => setWidth(window.innerWidth);
    update();
    window.addEventListener('resize', update);
    return () => window.removeEventListener('resize', update);
  }, []);

  const compactBreakpoint = mode === 'chat' ? 1780 : 1740;
  const denseBreakpoint = mode === 'chat' ? 1520 : 1480;
  const separatorsBreakpoint = mode === 'chat' ? 1420 : 1380;

  let density: DesktopHeaderDensity = 'roomy';
  if (width < compactBreakpoint) density = 'compact';
  if (width < denseBreakpoint) density = 'dense';

  let monthLabelMode: DesktopMonthLabelMode = 'full';
  if (width < 1480) monthLabelMode = 'short';
  if (width < 1280) monthLabelMode = 'initial';
  if (width < 1080) monthLabelMode = 'icon';

  return {
    density,
    isStacked: false,
    showSeparators: width >= separatorsBreakpoint,
    allowWrap: width < 520,
    compactStatusPills: width < 1220,
    iconOnlyFilters: width < 980,
    hideIdentitySubtitle: width < 1400,
    monthLabelMode,
    iconOnlyPrimaryModes: width < 1160,
    iconOnlyGovernModes: width < 1360,
    width,
  };
}

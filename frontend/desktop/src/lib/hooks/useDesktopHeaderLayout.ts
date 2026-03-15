import { useEffect, useState } from 'react';

export type DesktopHeaderDensity = 'roomy' | 'compact' | 'dense';

interface DesktopHeaderLayout {
  density: DesktopHeaderDensity;
  isStacked: boolean;
  showSeparators: boolean;
  allowWrap: boolean;
  compactStatusPills: boolean;
  iconOnlyFilters: boolean;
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

  const compactBreakpoint = mode === 'chat' ? 1700 : 1640;
  const denseBreakpoint = mode === 'chat' ? 1460 : 1400;
  const separatorsBreakpoint = mode === 'chat' ? 1560 : 1520;

  let density: DesktopHeaderDensity = 'roomy';
  if (width < compactBreakpoint) density = 'compact';
  if (width < denseBreakpoint) density = 'dense';

  return {
    density,
    isStacked: false,
    showSeparators: width >= separatorsBreakpoint,
    allowWrap: width < 1120,
    compactStatusPills: width < 1600,
    iconOnlyFilters: width < 1500,
    width,
  };
}

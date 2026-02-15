import { useMediaQuery } from './useMediaQuery';

// Mobile breakpoint is intentionally strict because this shell becomes the future native layout.
export function useIsMobile(): boolean {
  return useMediaQuery('(max-width: 767px)');
}

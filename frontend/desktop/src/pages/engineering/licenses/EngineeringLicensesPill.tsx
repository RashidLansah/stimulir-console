import { Link, useLocation } from 'react-router-dom';
import { KeyRound } from 'lucide-react';
import { cn } from '@/lib/utils';

/**
 * Floating "Licenses" pill rendered on the engineering workspace surfaces
 * (chat, govern, license pages). It's the discoverability handle for the
 * Hybrie license management area without modifying the giant DesktopSplitView
 * / ContextStudio header layouts.
 *
 * Hidden on mobile shells (the mobile route already lives in `/mobile/...`).
 */
export function EngineeringLicensesPill() {
  const location = useLocation();
  const path = location.pathname || '';

  const showOnEngineering =
    path.startsWith('/ops/engineering') &&
    // Already on the licenses surface — don't double up.
    !path.startsWith('/ops/engineering/licenses');
  if (!showOnEngineering) return null;

  return (
    <div className="pointer-events-none fixed bottom-6 right-6 z-30 hidden sm:block">
      <Link
        to="/ops/engineering/licenses"
        data-testid="engineering-licenses-pill"
        className={cn(
          'pointer-events-auto inline-flex items-center gap-2 rounded-full border border-primary/30 bg-card px-4 py-2 text-sm font-semibold text-foreground shadow-md',
          'hover:bg-secondary'
        )}
      >
        <KeyRound className="h-4 w-4 text-primary" />
        Licenses
      </Link>
    </div>
  );
}

export default EngineeringLicensesPill;

import { useMemo } from 'react';
import { Link } from 'react-router-dom';
import { Wrench } from 'lucide-react';
import { DeveloperWorker } from '@/components/developer-worker/DeveloperWorker';
import { BusinessSwitcher } from '@/components/profile/BusinessSwitcher';
import { StimulirLogo } from '@/components/brand/StimulirLogo';
import { useAuth } from '@/lib/auth/auth-context';
import { useBusiness } from '@/lib/business-context';

export function EngineeringOps() {
  const { user } = useAuth();
  const { activeProfile } = useBusiness();

  const chatSessionId = useMemo(() => {
    const userId = (user as any)?.id || 'anonymous';
    const profileId = activeProfile?.id || 'global';
    return `engineering-ops:${userId}:${profileId}`;
  }, [activeProfile?.id, user]);

  return (
    <div className="finance-ops-theme flex h-screen flex-col bg-background">
      <header className="flex items-center justify-between border-b border-border bg-card px-4 py-3">
        <div className="flex min-w-0 items-center gap-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-card shadow-sm ring-1 ring-border">
            <StimulirLogo size={22} />
          </div>
          <BusinessSwitcher variant="header" subtitle="EngineeringOps" />
        </div>
        <div className="flex items-center gap-2">
          <div className="inline-flex items-center gap-2 rounded-xl border border-border bg-accent/50 px-3 py-1.5 text-xs font-semibold text-foreground">
            <Wrench className="h-3.5 w-3.5 text-primary" />
            Overlord only
          </div>
          <Link
            to="/ops/finance"
            className="rounded-xl border border-border bg-card px-3 py-1.5 text-xs font-medium text-foreground transition-colors hover:bg-secondary/60"
          >
            FinanceOps
          </Link>
        </div>
      </header>

      <main className="min-h-0 flex-1 p-4">
        <DeveloperWorker chatSessionId={chatSessionId} embedded autoStart={false} />
      </main>
    </div>
  );
}

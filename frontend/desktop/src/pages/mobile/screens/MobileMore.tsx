import { useMemo } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { ChevronRight, Plus, Settings, Building2, Calendar, LogOut } from 'lucide-react';
import type { OpsDomain } from '../MobileOpsShell';
import { useBusiness } from '@/lib/business-context';
import { useAuth } from '@/lib/auth/auth-context';
import { useScopeStore } from '@/lib/stores/scope-store';
import { cn } from '@/lib/utils';
import { useMobileBasePath } from '../MobileNavContext';
import { useBusinessAiAccess } from '@/lib/hooks/useBusinessAiAccess';
import { Badge } from '@/components/ui/badge';

export function MobileMore({ opsDomain }: { opsDomain: OpsDomain }) {
  const navigate = useNavigate();
  const basePath = useMobileBasePath();
  const { signOut } = useAuth();
  const { profiles, activeProfile, setActiveProfile } = useBusiness();
  const { availableWorkspaceDomains, getWorkspace } = useBusinessAiAccess();
  const monthScope = useScopeStore((s) => s.monthScope);
  const setMonthScope = useScopeStore((s) => s.setMonthScope);
  const [searchParams] = useSearchParams();
  const section = searchParams.get('section') || '';

  const rootPrefix = basePath.startsWith('/mobile/') ? '/mobile' : '/ops';

  const monthKey = `${monthScope.year}-${String(monthScope.month).padStart(2, '0')}`;
  const monthTitle = useMemo(() => {
    const d = new Date(monthScope.year, monthScope.month - 1, 1);
    return d.toLocaleString(undefined, { month: 'long', year: 'numeric' });
  }, [monthScope.month, monthScope.year]);

  const workspaceOptions = useMemo(
    () =>
      availableWorkspaceDomains.map((id) => ({
        id,
        label: id === 'engineering' ? 'Engineering' : id === 'growth' ? 'Growth' : 'Finance',
        preview: Boolean(getWorkspace(id)?.is_preview),
      })),
    [availableWorkspaceDomains, getWorkspace]
  );

  return (
    <div className="flex h-full flex-col overflow-hidden pb-[calc(4rem+env(safe-area-inset-bottom))]">
      <header className="flex-shrink-0 border-b border-border bg-card px-3 py-3">
        <div className="text-sm font-bold text-foreground">More</div>
        <div className="text-xs text-muted-foreground">Settings & profiles</div>
      </header>

      <main className="flex-1 min-h-0 overflow-y-auto px-3 py-3 space-y-4 [-webkit-overflow-scrolling:touch]">
        <section className="rounded-2xl border border-border bg-card p-3 shadow-sm">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Building2 className="h-4 w-4 text-muted-foreground" />
              <div>
                <div className="text-sm font-semibold">Business</div>
                <div className="text-xs text-muted-foreground">Switch company and workspace</div>
              </div>
            </div>
            <span className="text-xs font-semibold text-muted-foreground">{profiles.length}</span>
          </div>

          <div className={cn('mt-3 space-y-2', section === 'business' && 'ring-1 ring-primary/15 rounded-xl p-2')}
          >
            {profiles.map((p) => {
              const isActive = activeProfile?.id === p.id;
              return (
                <button
                  key={p.id}
                  type="button"
                  onClick={() => {
                    setActiveProfile(p);
                    navigate(`${basePath}/more?section=business`);
                  }}
                  className={cn(
                    'w-full rounded-xl border px-3 py-2 text-left transition-colors',
                    isActive
                      ? 'border-primary/25 bg-[hsl(var(--accent,28_30%_95%))]'
                      : 'border-border bg-card hover:bg-secondary/60'
                  )}
                >
                  <div className="flex items-center justify-between">
                    <div className="min-w-0">
                      <div className="truncate text-sm font-semibold">{p.name || 'Business'}</div>
                      <div className="truncate text-xs text-muted-foreground">{p.industry || 'Profile'}</div>
                    </div>
                    <ChevronRight className="h-4 w-4 text-muted-foreground" />
                  </div>
                </button>
              );
            })}

            <div className="mt-3 rounded-2xl border border-border bg-secondary/20 p-3">
              <div className="text-[11px] font-bold uppercase tracking-wider text-muted-foreground">
                Ops workspace
              </div>
              <div
                className={cn(
                  'mt-2 grid gap-2',
                  workspaceOptions.length <= 1
                    ? 'grid-cols-1'
                    : workspaceOptions.length === 2
                      ? 'grid-cols-2'
                      : 'grid-cols-3'
                )}
              >
                {workspaceOptions.map(({ id, label, preview }) => {
                  const active = opsDomain === id;
                  return (
                    <button
                      key={id}
                      type="button"
                      onClick={() => navigate(`${rootPrefix}/${id}/more?section=business`)}
                      className={cn(
                        'rounded-xl border px-2 py-2 text-xs font-bold transition-colors',
                        active
                          ? 'border-primary/25 bg-[hsl(var(--accent,28_30%_95%))] text-foreground'
                          : 'border-border bg-card hover:bg-secondary/60 text-muted-foreground'
                      )}
                    >
                      <span className="inline-flex items-center gap-1.5">
                        <span>{label}</span>
                        {preview ? (
                          <Badge
                            variant="secondary"
                            className="border-border bg-secondary/50 px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground"
                          >
                            Preview
                          </Badge>
                        ) : null}
                      </span>
                    </button>
                  );
                })}
              </div>
              <div className="mt-2 text-[11px] text-muted-foreground">
                Workspace is part of the company switcher.
              </div>
            </div>

            <button
              type="button"
              onClick={() => navigate('/profiles', { state: { from: `${basePath}/more?section=business` } })}
              className="w-full rounded-xl border border-border bg-card px-3 py-2 text-left hover:bg-secondary/60"
            >
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <Settings className="h-4 w-4 text-muted-foreground" />
                  <div>
                    <div className="text-sm font-semibold">Manage all profiles</div>
                    <div className="text-xs text-muted-foreground">Integrations, members, domains</div>
                  </div>
                </div>
                <ChevronRight className="h-4 w-4 text-muted-foreground" />
              </div>
            </button>

            <button
              type="button"
              onClick={() => navigate('/profiles', { state: { from: `${basePath}/more?section=business` } })}
              className="w-full rounded-xl bg-primary px-3 py-2 text-left text-sm font-bold text-primary-foreground"
            >
              <div className="flex items-center gap-2">
                <Plus className="h-4 w-4" />
                Add new business
              </div>
            </button>
          </div>
        </section>

        <section className="rounded-2xl border border-border bg-card p-3 shadow-sm">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Calendar className="h-4 w-4 text-muted-foreground" />
              <div>
                <div className="text-sm font-semibold">Month</div>
                <div className="text-xs text-muted-foreground">{monthTitle}</div>
              </div>
            </div>
            <span className="text-xs font-semibold text-muted-foreground">{monthKey}</span>
          </div>
          <div className={cn('mt-3 grid grid-cols-3 gap-2', section === 'month' && 'ring-1 ring-primary/15 rounded-xl p-2')}>
            {Array.from({ length: 12 }).map((_, idx) => {
              const m = idx + 1;
              const d = new Date(monthScope.year, idx, 1);
              const label = d.toLocaleString(undefined, { month: 'short' });
              const active = monthScope.month === m;
              return (
                <button
                  key={m}
                  type="button"
                  onClick={() => setMonthScope({ year: monthScope.year, month: m })}
                  className={cn(
                    'rounded-xl border px-2 py-2 text-xs font-bold transition-colors',
                    active
                      ? 'border-primary/25 bg-[hsl(var(--accent,28_30%_95%))] text-foreground'
                      : 'border-border bg-card hover:bg-secondary/60 text-muted-foreground'
                  )}
                >
                  {label}
                </button>
              );
            })}
          </div>
        </section>

        <section className="rounded-2xl border border-border bg-card p-3 shadow-sm">
          <button
            type="button"
            onClick={async () => {
              await signOut();
              navigate('/login', { replace: true });
            }}
            className="w-full rounded-xl border border-destructive/20 bg-destructive/5 px-3 py-3 text-left hover:bg-destructive/10"
          >
            <div className="flex items-center gap-2 text-sm font-bold text-destructive">
              <LogOut className="h-4 w-4" />
              Sign Out
            </div>
          </button>
        </section>
      </main>
    </div>
  );
}

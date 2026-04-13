import { useEffect, useState } from 'react';
import { BarChart3, CheckCircle2, XCircle, GraduationCap } from 'lucide-react';
import apiClient from '@/lib/api/client';
import { cn } from '@/lib/utils';
import { TUTOR_FEATURE_REGISTRY } from '@/lib/tutor/feature-registry';

interface ProficiencyRecord {
  completions: number;
  tutor_shown_count: number;
  tutor_followed_count: number;
  tutor_dismissed_count: number;
}

interface TutorActivityUser {
  user_id: string;
  email: string | null;
  display_name: string | null;
  features: Record<string, ProficiencyRecord>;
  total_completions: number;
  total_shown: number;
  total_dismissed: number;
}

const FEATURE_LABELS: Record<string, string> = Object.fromEntries(
  TUTOR_FEATURE_REGISTRY.map((f) => [f.key, f.label]),
);

export function TutorActivity({ embedded }: { embedded?: boolean }) {
  const [users, setUsers] = useState<TutorActivityUser[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const res = await apiClient.get('/api/v1/tutor/activity');
        if (!cancelled) setUsers(res.data?.users ?? []);
      } catch {
        // silent
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, []);

  if (loading) {
    return (
      <div className={cn('rounded-2xl border border-border bg-card p-6', embedded && 'shadow-none')}>
        <div className="flex items-center gap-2 text-sm text-muted-foreground">
          <GraduationCap className="h-4 w-4 animate-pulse" />
          Loading tutor activity...
        </div>
      </div>
    );
  }

  if (users.length === 0) {
    return (
      <div className={cn('rounded-2xl border border-border bg-card p-6', embedded && 'shadow-none')}>
        <div className="flex items-center gap-2 text-sm text-muted-foreground">
          <GraduationCap className="h-4 w-4" />
          No tutor activity recorded yet.
        </div>
      </div>
    );
  }

  return (
    <div className={cn('rounded-2xl border border-border bg-card overflow-hidden', embedded && 'shadow-none')}>
      <div className="flex items-center gap-2 border-b border-border px-6 py-4">
        <GraduationCap className="h-4 w-4 text-primary" />
        <h3 className="text-sm font-bold uppercase tracking-wider text-muted-foreground">
          Tutor Activity
        </h3>
        <span className="ml-auto text-xs text-muted-foreground">{users.length} users</span>
      </div>

      <div className="divide-y divide-border">
        {users.map((user) => (
          <div key={user.user_id} className="px-6 py-4">
            <div className="mb-3 flex items-center justify-between gap-3">
              <div className="min-w-0">
                <p className="truncate text-sm font-medium">
                  {user.display_name || user.email || user.user_id.slice(0, 8)}
                </p>
                {user.email && user.display_name ? (
                  <p className="truncate text-xs text-muted-foreground">{user.email}</p>
                ) : null}
              </div>
              <div className="flex shrink-0 items-center gap-3 text-xs text-muted-foreground">
                <span className="flex items-center gap-1" title="Features completed">
                  <CheckCircle2 className="h-3.5 w-3.5 text-green-600" />
                  {user.total_completions}
                </span>
                <span className="flex items-center gap-1" title="Times shown">
                  <BarChart3 className="h-3.5 w-3.5" />
                  {user.total_shown}
                </span>
                <span className="flex items-center gap-1" title="Times dismissed">
                  <XCircle className="h-3.5 w-3.5 text-red-400" />
                  {user.total_dismissed}
                </span>
              </div>
            </div>

            <div className="flex flex-wrap gap-1.5">
              {TUTOR_FEATURE_REGISTRY.map((feature) => {
                const prof = user.features[feature.key];
                const completed = prof && prof.completions > 0;
                const shown = prof && prof.tutor_shown_count > 0;
                return (
                  <span
                    key={feature.key}
                    className={cn(
                      'inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-medium border',
                      completed
                        ? 'border-green-200 bg-green-50 text-green-700'
                        : shown
                          ? 'border-amber-200 bg-amber-50 text-amber-700'
                          : 'border-border bg-secondary/30 text-muted-foreground',
                    )}
                    title={`${FEATURE_LABELS[feature.key] || feature.key}: ${completed ? 'Completed' : shown ? `Shown ${prof.tutor_shown_count}x` : 'Not started'}`}
                  >
                    {completed ? (
                      <CheckCircle2 className="h-2.5 w-2.5" />
                    ) : null}
                    {FEATURE_LABELS[feature.key] || feature.key}
                  </span>
                );
              })}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

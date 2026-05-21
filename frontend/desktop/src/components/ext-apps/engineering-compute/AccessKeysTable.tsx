import { KeyRound, Ban } from 'lucide-react';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { useToast } from '@/components/ui/toaster';
import { cn } from '@/lib/utils';
import { CopyableInline } from './CopyableInline';

export type AccessKeyEnv = 'prod' | 'staging' | 'dev';
export type AccessKeyStatus = 'active' | 'revoked' | 'expired';

export interface AccessKeyRow {
  id: string;
  name: string;
  env: AccessKeyEnv;
  prefix: string;
  created_by: string;
  last_used_at: string | null;
  status: AccessKeyStatus;
}

export interface AccessKeysTableProps {
  title?: string;
  description?: string;
  rows: AccessKeyRow[];
  className?: string;
  /** Called when a row's Revoke button is clicked. Receives the row so
   *  the parent can show a confirmation dialog and POST DELETE
   *  `/api/v1/workspace/api-keys/{id}`. When omitted, the button shows
   *  a P0 fallback toast so the component remains self-contained in
   *  chat contexts where there's no parent to handle the click. */
  onRevoke?: (row: AccessKeyRow) => void | Promise<void>;
}

function envBadgeClass(env: AccessKeyEnv): string {
  if (env === 'prod') return 'bg-primary/10 text-primary';
  if (env === 'staging') return 'bg-secondary text-secondary-foreground';
  return 'bg-muted text-muted-foreground';
}

function statusBadgeClass(status: AccessKeyStatus): string {
  if (status === 'active') return 'bg-primary/10 text-primary';
  if (status === 'revoked') return 'bg-destructive/10 text-destructive';
  return 'bg-muted text-muted-foreground';
}

function formatTimestamp(value: string | null): string {
  if (!value) return '--';
  const dt = new Date(value);
  if (Number.isNaN(dt.getTime())) return value;
  return dt.toLocaleString();
}

export function AccessKeysTable({
  title = 'API access keys',
  description = 'Workspace-scoped keys for HybrIE SDK and console use. The full plaintext is shown exactly once at issue time; only the prefix and a blake3 hash are kept server-side after that.',
  rows,
  className,
  onRevoke,
}: AccessKeysTableProps) {
  const { addToast } = useToast();

  const handleRevoke = (row: AccessKeyRow) => {
    if (onRevoke) {
      void onRevoke(row);
      return;
    }
    // Chat-context fallback: no parent handler wired, so point the user
    // to the Adaptive Inference tab where the action lives.
    addToast(
      `Open Business Profiles → Adaptive Inference to revoke "${row.name}".`,
      'info',
    );
  };

  return (
    <Card className={cn('border-border bg-card text-card-foreground', className)}>
      <CardHeader className="flex flex-row items-start gap-3 space-y-0 p-4">
        <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-primary/10 text-primary">
          <KeyRound className="h-4 w-4" />
        </div>
        <div className="min-w-0 flex-1">
          <CardTitle className="text-base font-semibold leading-tight">{title}</CardTitle>
          {description ? (
            <CardDescription className="text-xs text-muted-foreground">{description}</CardDescription>
          ) : null}
        </div>
      </CardHeader>
      <CardContent className="p-0">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-border bg-muted/40 text-[11px] uppercase tracking-wide text-muted-foreground">
              <tr>
                <th className="px-4 py-2 font-medium">Name</th>
                <th className="px-4 py-2 font-medium">Env</th>
                <th className="px-4 py-2 font-medium" title="The full plaintext key is shown only once when issued. After that, only the prefix is stored server-side.">
                  Key prefix
                </th>
                <th className="px-4 py-2 font-medium">Created by</th>
                <th className="px-4 py-2 font-medium">Last used</th>
                <th className="px-4 py-2 font-medium">Status</th>
                <th className="px-4 py-2 font-medium text-right">Actions</th>
              </tr>
            </thead>
            <tbody>
              {rows.length === 0 ? (
                <tr>
                  <td colSpan={7} className="px-4 py-6 text-center text-xs text-muted-foreground">
                    No keys issued yet.
                  </td>
                </tr>
              ) : null}
              {rows.map((row) => (
                <tr key={row.id} className="border-b border-border last:border-0">
                  <td className="px-4 py-2 font-medium text-foreground">{row.name}</td>
                  <td className="px-4 py-2">
                    <span className={cn('rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase', envBadgeClass(row.env))}>
                      {row.env}
                    </span>
                  </td>
                  <td className="px-4 py-2">
                    {/* Prefix is the only identifier we keep server-side after
                        the key is issued — the full plaintext is shown once at
                        creation and then dropped. We wrap it in CopyableInline
                        so users can grab the prefix for support tickets / log
                        searches, with a clarifying toast so they understand
                        they're NOT copying the full key (the full key is gone). */}
                    <CopyableInline
                      value={row.prefix}
                      revealed={true}
                      toggleable={false}
                      ariaLabel={`Copy key prefix ${row.prefix}`}
                      toastMessage="Copied prefix — the full plaintext is only shown once when the key is issued."
                    />
                  </td>
                  <td className="px-4 py-2 text-xs text-muted-foreground">{row.created_by}</td>
                  <td className="px-4 py-2 text-xs text-muted-foreground">{formatTimestamp(row.last_used_at)}</td>
                  <td className="px-4 py-2">
                    <span className={cn('rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase', statusBadgeClass(row.status))}>
                      {row.status}
                    </span>
                  </td>
                  <td className="px-4 py-2 text-right">
                    <button
                      type="button"
                      onClick={() => handleRevoke(row)}
                      disabled={row.status !== 'active'}
                      className="inline-flex items-center gap-1.5 rounded-md border border-border bg-background px-2 py-1 text-xs font-medium text-foreground transition-colors hover:bg-secondary disabled:cursor-not-allowed disabled:opacity-50"
                      aria-label={`Revoke ${row.name}`}
                    >
                      <Ban className="h-3 w-3" />
                      Revoke
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </CardContent>
    </Card>
  );
}

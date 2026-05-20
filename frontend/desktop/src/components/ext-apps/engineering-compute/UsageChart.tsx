import { useMemo } from 'react';
import {
  Area,
  AreaChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { LineChart as LineChartIcon } from 'lucide-react';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { cn } from '@/lib/utils';

export type UsageWindow = '24h' | '7d' | '30d' | '90d' | 'mtd' | 'ytd';
export type UsageGroupBy = 'model' | 'provider' | 'mode' | 'api_key' | 'none';
export type UsageChartKind = 'line' | 'area';

export interface UsageChartPoint {
  ts: string;
  tokens_in?: number;
  tokens_out?: number;
  cost_gbp?: number;
}

export interface UsageChartProps {
  title?: string;
  description?: string;
  data: UsageChartPoint[];
  group_by?: UsageGroupBy;
  window?: UsageWindow;
  /** Visual variant. */
  kind?: UsageChartKind;
  className?: string;
}

const TOKENS_IN_COLOR = 'hsl(var(--chat-accent, var(--primary)))';
const TOKENS_OUT_COLOR = 'hsl(var(--ring))';
const COST_COLOR = 'hsl(var(--foreground))';

function formatTsTick(value: string): string {
  if (!value) return '';
  const dt = new Date(value);
  if (Number.isNaN(dt.getTime())) return value;
  return dt.toLocaleDateString(undefined, { month: 'short', day: '2-digit' });
}

function formatNumber(value: number | string | null | undefined): string {
  if (value === null || value === undefined || value === '') return '--';
  const n = typeof value === 'number' ? value : Number(value);
  if (!Number.isFinite(n)) return String(value);
  return n.toLocaleString();
}

function formatCurrencyGbp(value: number | string | null | undefined): string {
  if (value === null || value === undefined || value === '') return '--';
  const n = typeof value === 'number' ? value : Number(value);
  if (!Number.isFinite(n)) return String(value);
  return `£${n.toFixed(2)}`;
}

interface TooltipEntry {
  name?: string;
  value?: number | string | null;
  color?: string;
  dataKey?: string;
}

function UsageTooltip({
  active,
  payload,
  label,
}: {
  active?: boolean;
  payload?: TooltipEntry[];
  label?: string;
}) {
  if (!active || !payload || payload.length === 0) return null;
  return (
    <div className="rounded-md border border-border bg-background px-3 py-2 text-xs shadow-md">
      <div className="mb-1 font-semibold text-foreground">{label}</div>
      <div className="space-y-0.5">
        {payload.map((entry) => {
          const isCost = entry.dataKey === 'cost_gbp';
          return (
            <div key={`${entry.dataKey}`} className="flex items-center gap-2 text-muted-foreground">
              <span className="inline-block h-2 w-2 rounded-full" style={{ backgroundColor: entry.color }} />
              <span className="font-medium text-foreground">{entry.name}</span>
              <span>{isCost ? formatCurrencyGbp(entry.value) : formatNumber(entry.value)}</span>
            </div>
          );
        })}
      </div>
    </div>
  );
}

export function UsageChart({
  title = 'Usage over time',
  description,
  data,
  group_by = 'none',
  window = '30d',
  kind = 'line',
  className,
}: UsageChartProps) {
  const subtitle = useMemo(() => {
    const parts: string[] = [];
    if (window) parts.push(`window: ${window}`);
    if (group_by) parts.push(`grouped by: ${group_by}`);
    return parts.join(' · ');
  }, [window, group_by]);

  return (
    <Card className={cn('border-border bg-card text-card-foreground', className)}>
      <CardHeader className="flex flex-row items-start gap-3 space-y-0 p-4">
        <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-primary/10 text-primary">
          <LineChartIcon className="h-4 w-4" />
        </div>
        <div className="min-w-0 flex-1">
          <CardTitle className="text-base font-semibold leading-tight">{title}</CardTitle>
          <CardDescription className="text-xs text-muted-foreground">
            {description || subtitle}
          </CardDescription>
        </div>
      </CardHeader>
      <CardContent className="p-4 pt-0">
        <div className="h-64 w-full">
          <ResponsiveContainer width="100%" height="100%">
            {kind === 'area' ? (
              <AreaChart data={data} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
                <CartesianGrid stroke="hsl(var(--border))" strokeDasharray="3 3" vertical={false} />
                <XAxis
                  dataKey="ts"
                  tickFormatter={formatTsTick}
                  tick={{ fill: 'hsl(var(--muted-foreground))', fontSize: 11 }}
                  axisLine={false}
                  tickLine={false}
                />
                <YAxis
                  yAxisId="tokens"
                  tick={{ fill: 'hsl(var(--muted-foreground))', fontSize: 11 }}
                  axisLine={false}
                  tickLine={false}
                  width={48}
                  tickFormatter={(v) => formatNumber(v as number)}
                />
                <YAxis
                  yAxisId="cost"
                  orientation="right"
                  tick={{ fill: 'hsl(var(--muted-foreground))', fontSize: 11 }}
                  axisLine={false}
                  tickLine={false}
                  width={48}
                  tickFormatter={(v) => formatCurrencyGbp(v as number)}
                />
                <Tooltip content={<UsageTooltip />} />
                <Legend wrapperStyle={{ fontSize: 11, color: 'hsl(var(--muted-foreground))' }} />
                <Area
                  yAxisId="tokens"
                  type="monotone"
                  dataKey="tokens_in"
                  name="Tokens in"
                  stroke={TOKENS_IN_COLOR}
                  fill={TOKENS_IN_COLOR}
                  fillOpacity={0.18}
                />
                <Area
                  yAxisId="tokens"
                  type="monotone"
                  dataKey="tokens_out"
                  name="Tokens out"
                  stroke={TOKENS_OUT_COLOR}
                  fill={TOKENS_OUT_COLOR}
                  fillOpacity={0.12}
                />
                <Area
                  yAxisId="cost"
                  type="monotone"
                  dataKey="cost_gbp"
                  name="Cost (GBP)"
                  stroke={COST_COLOR}
                  fill={COST_COLOR}
                  fillOpacity={0.05}
                />
              </AreaChart>
            ) : (
              <LineChart data={data} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
                <CartesianGrid stroke="hsl(var(--border))" strokeDasharray="3 3" vertical={false} />
                <XAxis
                  dataKey="ts"
                  tickFormatter={formatTsTick}
                  tick={{ fill: 'hsl(var(--muted-foreground))', fontSize: 11 }}
                  axisLine={false}
                  tickLine={false}
                />
                <YAxis
                  yAxisId="tokens"
                  tick={{ fill: 'hsl(var(--muted-foreground))', fontSize: 11 }}
                  axisLine={false}
                  tickLine={false}
                  width={48}
                  tickFormatter={(v) => formatNumber(v as number)}
                />
                <YAxis
                  yAxisId="cost"
                  orientation="right"
                  tick={{ fill: 'hsl(var(--muted-foreground))', fontSize: 11 }}
                  axisLine={false}
                  tickLine={false}
                  width={48}
                  tickFormatter={(v) => formatCurrencyGbp(v as number)}
                />
                <Tooltip content={<UsageTooltip />} />
                <Legend wrapperStyle={{ fontSize: 11, color: 'hsl(var(--muted-foreground))' }} />
                <Line
                  yAxisId="tokens"
                  type="monotone"
                  dataKey="tokens_in"
                  name="Tokens in"
                  stroke={TOKENS_IN_COLOR}
                  dot={false}
                  strokeWidth={2}
                />
                <Line
                  yAxisId="tokens"
                  type="monotone"
                  dataKey="tokens_out"
                  name="Tokens out"
                  stroke={TOKENS_OUT_COLOR}
                  dot={false}
                  strokeWidth={2}
                />
                <Line
                  yAxisId="cost"
                  type="monotone"
                  dataKey="cost_gbp"
                  name="Cost (GBP)"
                  stroke={COST_COLOR}
                  dot={false}
                  strokeWidth={1.5}
                  strokeDasharray="4 3"
                />
              </LineChart>
            )}
          </ResponsiveContainer>
        </div>
        {import.meta.env.DEV ? (
          <pre className="mt-4 max-h-48 overflow-auto rounded-md border border-dashed border-border bg-muted/30 p-2 text-[10px] text-muted-foreground">
            {JSON.stringify({ title, description, group_by, window, kind, data }, null, 2)}
          </pre>
        ) : null}
      </CardContent>
    </Card>
  );
}

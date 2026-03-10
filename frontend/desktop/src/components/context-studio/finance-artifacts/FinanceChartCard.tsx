import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import type { FinanceChartArtifact } from '@/lib/types/finance-artifacts';
import { cn } from '@/lib/utils';

interface FinanceChartCardProps {
  artifact: FinanceChartArtifact;
  className?: string;
}

const SERIES_PALETTE = [
  'hsl(var(--chat-accent))',
  'hsl(var(--foreground))',
  'hsl(var(--ring))',
  'hsl(var(--muted-foreground))',
];

function resolveSeriesColor(color: string | null | undefined, index: number): string {
  if (color) return color;
  return SERIES_PALETTE[index % SERIES_PALETTE.length];
}

function formatTooltipValue(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === '') {
    return 'n/a';
  }
  return String(value);
}

function ChartTooltipContent({
  active,
  payload,
  label,
}: {
  active?: boolean;
  payload?: Array<{ name?: string; value?: string | number | null; color?: string }>;
  label?: string | number;
}) {
  if (!active || !payload || payload.length === 0) return null;

  return (
    <div className="rounded-xl border border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] px-3 py-2 shadow-sm">
      <div className="mb-2 text-xs font-semibold uppercase tracking-[0.14em] text-[hsl(var(--chat-muted,30_10%_55%))]">
        {label}
      </div>
      <div className="space-y-1.5">
        {payload.map((entry) => (
          <div key={`${entry.name}-${entry.value}`} className="flex items-center gap-2 text-sm text-foreground">
            <span className="text-[hsl(var(--chat-accent))]">•</span>
            <span className="font-medium">{entry.name}</span>
            <span className="text-[hsl(var(--chat-muted,30_10%_55%))]">{formatTooltipValue(entry.value)}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

export function FinanceChartCard({ artifact, className }: FinanceChartCardProps) {
  return (
    <Card
      className={cn(
        'border-[hsl(var(--chat-border,30_15%_90%))] bg-[hsl(var(--chat-surface,0_0%_100%))] shadow-none',
        className,
      )}
    >
      <CardHeader className="space-y-1 pb-2">
        <CardTitle className="text-lg leading-tight">{artifact.title}</CardTitle>
        {artifact.subtitle ? (
          <CardDescription className="text-[hsl(var(--chat-muted,30_10%_55%))]">
            {artifact.subtitle}
          </CardDescription>
        ) : null}
      </CardHeader>
      <CardContent className="pt-0">
        <div className="h-72 w-full">
          <ResponsiveContainer width="100%" height="100%">
            {artifact.chartType === 'bar' ? (
              <BarChart data={artifact.data}>
                <CartesianGrid stroke="hsl(var(--chat-border))" strokeDasharray="3 3" vertical={false} />
                <XAxis
                  dataKey={artifact.xKey}
                  tick={{ fill: 'hsl(var(--chat-muted))', fontSize: 12 }}
                  axisLine={false}
                  tickLine={false}
                />
                <YAxis
                  tick={{ fill: 'hsl(var(--chat-muted))', fontSize: 12 }}
                  axisLine={false}
                  tickLine={false}
                />
                <Tooltip content={<ChartTooltipContent />} />
                {artifact.series.map((series, index) => (
                  <Bar
                    key={series.key}
                    dataKey={series.key}
                    name={series.label}
                    radius={[8, 8, 0, 0]}
                    fill={resolveSeriesColor(series.color, index)}
                  >
                    {artifact.data.map((entry, cellIndex) => (
                      <Cell
                        key={`${series.key}-${cellIndex}`}
                        fill={resolveSeriesColor(series.color, cellIndex + index)}
                      />
                    ))}
                  </Bar>
                ))}
              </BarChart>
            ) : (
              <LineChart data={artifact.data}>
                <CartesianGrid stroke="hsl(var(--chat-border))" strokeDasharray="3 3" vertical={false} />
                <XAxis
                  dataKey={artifact.xKey}
                  tick={{ fill: 'hsl(var(--chat-muted))', fontSize: 12 }}
                  axisLine={false}
                  tickLine={false}
                />
                <YAxis
                  tick={{ fill: 'hsl(var(--chat-muted))', fontSize: 12 }}
                  axisLine={false}
                  tickLine={false}
                />
                <Tooltip content={<ChartTooltipContent />} />
                {artifact.series.map((series, index) => (
                  <Line
                    key={series.key}
                    type="monotone"
                    dataKey={series.key}
                    name={series.label}
                    stroke={resolveSeriesColor(series.color, index)}
                    strokeWidth={2.5}
                    dot={{ r: 3 }}
                    activeDot={{ r: 5 }}
                  />
                ))}
              </LineChart>
            )}
          </ResponsiveContainer>
        </div>
      </CardContent>
    </Card>
  );
}

import React, { useMemo, useState } from 'react';
import {
  Linking,
  LayoutChangeEvent,
  StyleSheet,
  Text,
  TouchableOpacity,
  View,
} from 'react-native';
import Svg, { Circle, Line, Polyline, Rect } from 'react-native-svg';

import type { ParsedArtifact } from '../../lib/artifacts';
import {
  FINANCE_ARTIFACT_MIME,
  parseFinanceArtifactContent,
  type FinanceActionResultArtifact,
  type FinanceChartArtifact,
  type FinanceDashboardArtifact,
  type FinanceKpiArtifact,
  type FinancePendingConfirmationArtifact,
  type FinanceTimelineArtifact,
  type FinanceUiArtifact,
} from '../../lib/finance-artifacts';
import { colors, radii, spacing, typography } from '../../lib/theme';
import { Icon } from './Icon';

const CHART_PALETTE = [colors.primary, colors.info, colors.success, colors.warning];

export function isFinanceArtifact(artifact: ParsedArtifact | null | undefined): boolean {
  return String(artifact?.type || '').trim().toLowerCase() === FINANCE_ARTIFACT_MIME;
}

interface FinanceArtifactPanelProps {
  artifact: ParsedArtifact;
  compact?: boolean;
}

function trendLabel(kpi: FinanceKpiArtifact): string | null {
  if (kpi.delta) return kpi.delta;
  if (kpi.trend === 'up') return 'Trending up';
  if (kpi.trend === 'down') return 'Trending down';
  if (kpi.trend === 'flat') return 'Flat';
  return null;
}

function renderFinanceArtifact(artifact: FinanceUiArtifact, compact: boolean) {
  if (artifact.kind === 'kpi') return <FinanceKpiCard artifact={artifact} compact={compact} />;
  if (artifact.kind === 'chart') return <FinanceChartCard artifact={artifact} compact={compact} />;
  if (artifact.kind === 'timeline') return <FinanceTimelineCard artifact={artifact} compact={compact} />;
  return <FinanceActionCard artifact={artifact} compact={compact} />;
}

export function FinanceArtifactPanel({ artifact, compact = false }: FinanceArtifactPanelProps) {
  const parsed = useMemo(() => parseFinanceArtifactContent(String(artifact.content || '')), [artifact.content]);

  if (!parsed) {
    return (
      <View style={[styles.invalidWrap, compact && styles.invalidWrapCompact]}>
        <Text style={styles.invalidTitle}>Finance artifact payload is invalid.</Text>
        <Text style={styles.invalidBody} numberOfLines={compact ? 6 : undefined}>
          {String(artifact.content || '').trim()}
        </Text>
      </View>
    );
  }

  if (parsed.kind === 'dashboard') {
    const kpis = parsed.artifacts.filter((item): item is FinanceKpiArtifact => item.kind === 'kpi');
    const secondary = parsed.artifacts.filter((item) => item.kind !== 'kpi');
    return (
      <View style={styles.dashboardWrap}>
        {parsed.intent ? (
          <View style={styles.intentBadge}>
            <Text style={styles.intentBadgeText}>{parsed.intent}</Text>
          </View>
        ) : null}
        {kpis.length > 0 ? (
          <View style={styles.kpiGrid}>
            {kpis.map((item) => (
              <FinanceKpiCard key={item.id} artifact={item} compact={compact} />
            ))}
          </View>
        ) : null}
        {secondary.map((item) => (
          <View key={item.id} style={compact ? styles.dashboardSectionCompact : undefined}>
            {renderFinanceArtifact(item, compact)}
          </View>
        ))}
      </View>
    );
  }

  return renderFinanceArtifact(parsed, compact);
}

function FinanceKpiCard({ artifact, compact }: { artifact: FinanceKpiArtifact; compact: boolean }) {
  const label = trendLabel(artifact);
  return (
    <View style={[styles.card, styles.kpiCard, compact && styles.kpiCardCompact]}>
      <Text style={styles.kpiLabel}>{artifact.label}</Text>
      <Text style={styles.kpiValue}>{artifact.value}</Text>
      {label ? (
        <View style={styles.kpiTrendRow}>
          <Icon
            name={artifact.trend === 'down' ? 'trending-down' : 'trending-up'}
            size={12}
            color={artifact.trend === 'down' ? colors.reject : colors.success}
          />
          <Text
            style={[
              styles.kpiDelta,
              artifact.trend === 'down' ? styles.kpiDeltaDown : styles.kpiDeltaUp,
            ]}
          >
            {label}
          </Text>
        </View>
      ) : null}
      {artifact.footnote ? (
        <Text style={styles.kpiFootnote} numberOfLines={compact ? 2 : undefined}>
          {artifact.footnote}
        </Text>
      ) : null}
    </View>
  );
}

function FinanceChartCard({ artifact, compact }: { artifact: FinanceChartArtifact; compact: boolean }) {
  return (
    <View style={[styles.card, compact && styles.cardCompact]}>
      <Text style={styles.sectionTitle}>{artifact.title}</Text>
      {artifact.subtitle ? <Text style={styles.sectionSubtitle}>{artifact.subtitle}</Text> : null}
      <ChartCanvas artifact={artifact} compact={compact} />
    </View>
  );
}

function ChartCanvas({ artifact, compact }: { artifact: FinanceChartArtifact; compact: boolean }) {
  const [width, setWidth] = useState(0);
  const height = compact ? 148 : 176;
  const chartWidth = Math.max(220, width || 0);
  const chartHeight = height - 30;
  const xKey = String(artifact.xKey || '').trim();
  const labels = artifact.data.map((row) => String(row?.[xKey] ?? ''));
  const series = artifact.series.map((item, index) => ({
    ...item,
    color: item.color || CHART_PALETTE[index % CHART_PALETTE.length],
  }));
  const numericValues = artifact.data.flatMap((row) =>
    series
      .map((item) => Number(row?.[item.key]))
      .filter((value) => Number.isFinite(value)),
  );
  const maxValue = numericValues.length > 0 ? Math.max(...numericValues, 1) : 1;

  const onLayout = (event: LayoutChangeEvent) => {
    setWidth(Math.max(0, Math.floor(event.nativeEvent.layout.width)));
  };

  const xForIndex = (index: number, total: number) => {
    if (total <= 1) return 18;
    const usableWidth = chartWidth - 36;
    return 18 + (usableWidth * index) / (total - 1);
  };

  const yForValue = (value: number) => {
    const normalized = maxValue <= 0 ? 0 : value / maxValue;
    return chartHeight - normalized * (chartHeight - 24) - 12;
  };

  return (
    <View onLayout={onLayout} style={styles.chartWrap}>
      <Svg width={chartWidth} height={chartHeight}>
        <Line x1="12" y1={chartHeight - 16} x2={chartWidth - 12} y2={chartHeight - 16} stroke={colors.border} strokeWidth="1" />
        <Line x1="18" y1="12" x2="18" y2={chartHeight - 12} stroke={colors.border} strokeWidth="1" />
        {artifact.chartType === 'bar'
          ? artifact.data.map((row, index) => {
              const barGroupWidth = (chartWidth - 48) / Math.max(artifact.data.length, 1);
              const seriesBarWidth = Math.max(10, (barGroupWidth - 8) / Math.max(series.length, 1));
              return series.map((item, seriesIndex) => {
                const value = Number(row?.[item.key]);
                if (!Number.isFinite(value)) return null;
                const x = 24 + index * barGroupWidth + seriesIndex * seriesBarWidth;
                const y = yForValue(value);
                const barHeight = chartHeight - 16 - y;
                return (
                  <Rect
                    key={`${item.key}-${index}`}
                    x={x}
                    y={y}
                    width={seriesBarWidth - 3}
                    height={Math.max(2, barHeight)}
                    rx="4"
                    fill={item.color}
                  />
                );
              });
            })
          : series.map((item) => {
              const points = artifact.data
                .map((row, index) => {
                  const value = Number(row?.[item.key]);
                  if (!Number.isFinite(value)) return null;
                  return `${xForIndex(index, artifact.data.length)},${yForValue(value)}`;
                })
                .filter(Boolean)
                .join(' ');
              if (!points) return null;
              return (
                <React.Fragment key={item.key}>
                  <Polyline
                    points={points}
                    fill="none"
                    stroke={item.color}
                    strokeWidth="2.4"
                    strokeLinejoin="round"
                    strokeLinecap="round"
                  />
                  {artifact.data.map((row, index) => {
                    const value = Number(row?.[item.key]);
                    if (!Number.isFinite(value)) return null;
                    return (
                      <Circle
                        key={`${item.key}-point-${index}`}
                        cx={xForIndex(index, artifact.data.length)}
                        cy={yForValue(value)}
                        r="3"
                        fill={item.color}
                      />
                    );
                  })}
                </React.Fragment>
              );
            })}
      </Svg>

      <View style={styles.chartLegend}>
        {series.map((item) => (
          <View key={item.key} style={styles.chartLegendItem}>
            <View style={[styles.chartLegendSwatch, { backgroundColor: item.color || colors.primary }]} />
            <Text style={styles.chartLegendText}>{item.label}</Text>
          </View>
        ))}
      </View>

      <View style={styles.chartLabels}>
        {labels.slice(0, compact ? 3 : 5).map((label, index) => (
          <Text key={`${label}-${index}`} style={styles.chartLabelText} numberOfLines={1}>
            {label}
          </Text>
        ))}
      </View>
    </View>
  );
}

function FinanceTimelineCard({ artifact, compact }: { artifact: FinanceTimelineArtifact; compact: boolean }) {
  const items = compact ? artifact.items.slice(0, 4) : artifact.items;
  return (
    <View style={[styles.card, compact && styles.cardCompact]}>
      <Text style={styles.sectionTitle}>{artifact.title}</Text>
      <View style={styles.timelineWrap}>
        {items.map((item, index) => (
          <View key={`${artifact.id}-${index}`} style={styles.timelineItem}>
            <View style={styles.timelineRail}>
              <View style={styles.timelineDot} />
              {index < items.length - 1 ? <View style={styles.timelineLine} /> : null}
            </View>
            <View style={styles.timelineBody}>
              <Text style={styles.timelineLabel}>{item.label}</Text>
              {item.detail ? <Text style={styles.timelineDetail}>{item.detail}</Text> : null}
              {item.timestamp ? <Text style={styles.timelineTimestamp}>{item.timestamp}</Text> : null}
            </View>
          </View>
        ))}
      </View>
    </View>
  );
}

function FinanceActionCard({
  artifact,
  compact,
}: {
  artifact: FinanceActionResultArtifact | FinancePendingConfirmationArtifact;
  compact: boolean;
}) {
  const isPending = artifact.kind === 'pending_confirmation';
  return (
    <View style={[styles.card, styles.actionCard, compact && styles.cardCompact]}>
      <View style={styles.actionHeader}>
        <View
          style={[
            styles.actionStatusPill,
            isPending ? styles.actionStatusPending : styles.actionStatusCompleted,
          ]}
        >
          <Text
            style={[
              styles.actionStatusText,
              isPending ? styles.actionStatusTextPending : styles.actionStatusTextCompleted,
            ]}
          >
            {isPending ? 'Approval' : artifact.status.replace(/_/g, ' ')}
          </Text>
        </View>
        <Text style={styles.actionToolText}>
          {isPending ? artifact.toolName : artifact.target}
        </Text>
      </View>
      <Text style={styles.sectionTitle}>{isPending ? artifact.actionLabel : artifact.label}</Text>
      <Text style={styles.actionSummary}>
        {isPending ? artifact.summary : artifact.detail || artifact.target}
      </Text>
      {isPending ? (
        <>
          {artifact.expiresAt ? <Text style={styles.actionMeta}>Expires {artifact.expiresAt}</Text> : null}
          <Text style={styles.actionHint}>Type approve or reject to continue.</Text>
        </>
      ) : artifact.externalUrl ? (
        <TouchableOpacity
          style={styles.externalLinkButton}
          onPress={() => {
            if (artifact.externalUrl) void Linking.openURL(artifact.externalUrl);
          }}
        >
          <Icon name="link" size={13} color={colors.primaryForeground} />
          <Text style={styles.externalLinkButtonText}>Open external record</Text>
        </TouchableOpacity>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  dashboardWrap: {
    gap: spacing.sm,
  },
  dashboardSectionCompact: {
    marginTop: spacing.xs,
  },
  intentBadge: {
    alignSelf: 'flex-start',
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondary,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.xs,
  },
  intentBadgeText: {
    ...typography.caption,
    color: colors.mutedForeground,
    textTransform: 'capitalize',
  },
  kpiGrid: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing.sm,
  },
  card: {
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.borderSoft,
    backgroundColor: colors.card,
    padding: spacing.md,
    gap: spacing.xs,
  },
  cardCompact: {
    padding: spacing.sm + 2,
  },
  kpiCard: {
    minWidth: 150,
    flexGrow: 1,
    flexBasis: '47%',
  },
  kpiCardCompact: {
    minWidth: 134,
  },
  kpiLabel: {
    ...typography.caption,
    color: colors.mutedForeground,
    textTransform: 'uppercase',
    letterSpacing: 0.4,
  },
  kpiValue: {
    ...typography.h2,
    color: colors.foreground,
    fontSize: 26,
    lineHeight: 32,
  },
  kpiTrendRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
  },
  kpiDelta: {
    ...typography.caption,
    fontWeight: '700',
  },
  kpiDeltaUp: {
    color: colors.success,
  },
  kpiDeltaDown: {
    color: colors.reject,
  },
  kpiFootnote: {
    ...typography.caption,
    color: colors.mutedForeground,
  },
  sectionTitle: {
    ...typography.bodyStrong,
    color: colors.foreground,
    fontSize: 15,
    lineHeight: 21,
  },
  sectionSubtitle: {
    ...typography.caption,
    color: colors.mutedForeground,
  },
  chartWrap: {
    gap: spacing.sm,
    paddingTop: spacing.xs,
  },
  chartLegend: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing.sm,
  },
  chartLegendItem: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
  },
  chartLegendSwatch: {
    width: 10,
    height: 10,
    borderRadius: radii.pill,
  },
  chartLegendText: {
    ...typography.caption,
    color: colors.mutedForeground,
  },
  chartLabels: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  chartLabelText: {
    ...typography.caption,
    color: colors.mutedForeground,
    flex: 1,
  },
  timelineWrap: {
    gap: spacing.sm,
    paddingTop: spacing.xs,
  },
  timelineItem: {
    flexDirection: 'row',
    gap: spacing.sm,
  },
  timelineRail: {
    width: 12,
    alignItems: 'center',
  },
  timelineDot: {
    width: 8,
    height: 8,
    borderRadius: radii.pill,
    backgroundColor: colors.primary,
    marginTop: 4,
  },
  timelineLine: {
    width: 2,
    flex: 1,
    backgroundColor: colors.border,
    marginTop: 4,
  },
  timelineBody: {
    flex: 1,
    paddingBottom: spacing.xs,
  },
  timelineLabel: {
    ...typography.bodyStrong,
    color: colors.foreground,
  },
  timelineDetail: {
    ...typography.body,
    color: colors.foreground,
  },
  timelineTimestamp: {
    ...typography.caption,
    color: colors.mutedForeground,
    marginTop: 2,
  },
  actionCard: {
    gap: spacing.sm,
  },
  actionHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  actionStatusPill: {
    borderRadius: radii.pill,
    borderWidth: 1,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.xs,
  },
  actionStatusPending: {
    borderColor: colors.warningBorder,
    backgroundColor: colors.warningSoft,
  },
  actionStatusCompleted: {
    borderColor: colors.successBorder,
    backgroundColor: colors.successSoft,
  },
  actionStatusText: {
    ...typography.caption,
    fontWeight: '700',
    textTransform: 'capitalize',
  },
  actionStatusTextPending: {
    color: colors.warning,
  },
  actionStatusTextCompleted: {
    color: colors.success,
  },
  actionToolText: {
    ...typography.caption,
    color: colors.mutedForeground,
  },
  actionSummary: {
    ...typography.body,
    color: colors.foreground,
  },
  actionMeta: {
    ...typography.caption,
    color: colors.mutedForeground,
  },
  actionHint: {
    ...typography.caption,
    color: colors.primary,
    fontWeight: '700',
  },
  externalLinkButton: {
    alignSelf: 'flex-start',
    minHeight: 34,
    borderRadius: radii.sm,
    backgroundColor: colors.primary,
    paddingHorizontal: spacing.md,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
  },
  externalLinkButtonText: {
    ...typography.caption,
    color: colors.primaryForeground,
    fontWeight: '700',
  },
  invalidWrap: {
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.rejectBorder,
    backgroundColor: colors.rejectSoft,
    padding: spacing.md,
    gap: spacing.xs,
  },
  invalidWrapCompact: {
    padding: spacing.sm + 2,
  },
  invalidTitle: {
    ...typography.bodyStrong,
    color: colors.reject,
  },
  invalidBody: {
    ...typography.caption,
    color: colors.foreground,
  },
});

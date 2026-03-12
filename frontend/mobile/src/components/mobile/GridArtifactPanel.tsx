import React, { useMemo } from 'react';
import {
  Platform,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from 'react-native';

import type { ParsedArtifact } from '../../lib/artifacts';
import {
  GRID_ARTIFACT_MIME,
  buildGridDisplayModel,
  formatGridCellValue,
  parseGridArtifactContent,
} from '../../lib/grid-artifacts';
import { colors, radii, spacing, typography } from '../../lib/theme';

const MONO_FONT = Platform.select({
  ios: 'Courier',
  android: 'monospace',
  default: 'Courier',
});

export function isGridArtifact(artifact: ParsedArtifact | null | undefined): boolean {
  return String(artifact?.type || '').trim().toLowerCase() === GRID_ARTIFACT_MIME;
}

interface GridArtifactPanelProps {
  artifact: ParsedArtifact;
  compact?: boolean;
}

export function GridArtifactPanel({ artifact, compact = false }: GridArtifactPanelProps) {
  const parsed = useMemo(() => parseGridArtifactContent(String(artifact.content || '')), [artifact.content]);
  const display = useMemo(() => (parsed ? buildGridDisplayModel(parsed) : null), [parsed]);

  if (!parsed || !display) {
    return (
      <View style={[styles.invalidWrap, compact && styles.invalidWrapCompact]}>
        <Text style={styles.invalidTitle}>Grid artifact payload is invalid.</Text>
        <Text style={styles.invalidBody} numberOfLines={compact ? 6 : undefined}>
          {String(artifact.content || '').trim()}
        </Text>
      </View>
    );
  }

  const rows = compact ? display.rows.slice(0, 4) : display.rows;
  const hiddenRowCount = Math.max(display.rows.length - rows.length, 0);

  return (
    <View style={[styles.card, compact && styles.cardCompact]}>
      <View style={styles.header}>
        <View style={styles.headerText}>
          <Text style={styles.title} numberOfLines={1}>
            {display.title}
          </Text>
          <View style={styles.badges}>
            <Badge>{`${display.rows.length} rows`}</Badge>
            <Badge>{`${display.columns.length} columns`}</Badge>
            {display.activeSheetName ? <Badge>{display.activeSheetName}</Badge> : null}
            {display.capabilities.editable ? <Badge>editable</Badge> : null}
            {display.source?.label ? <Badge>{display.source.label}</Badge> : null}
          </View>
        </View>
      </View>

      {rows.length === 0 ? (
        <View style={styles.emptyWrap}>
          <Text style={styles.emptyText}>No rows available.</Text>
        </View>
      ) : (
        <ScrollView horizontal showsHorizontalScrollIndicator={!compact}>
          <View style={styles.tableWrap}>
            <View style={styles.tableHeaderRow}>
              <View style={[styles.indexCell, styles.headerCell]}>
                <Text style={styles.headerCellText}>#</Text>
              </View>
              {display.columns.map((column) => (
                <View key={column.id} style={[styles.baseCell, styles.headerCell, column.width === 'xl' ? styles.cellXl : null]}>
                  <Text
                    style={[
                      styles.headerCellText,
                      column.align === 'right' ? styles.alignRight : column.align === 'center' ? styles.alignCenter : null,
                    ]}
                    numberOfLines={1}
                  >
                    {column.label}
                  </Text>
                </View>
              ))}
            </View>

            {rows.map((row, rowIndex) => (
              <View key={row.id} style={styles.tableRow}>
                <View style={styles.indexCell}>
                  <Text style={styles.indexCellText}>{rowIndex + 1}</Text>
                </View>
                {row.cells.map((cell, cellIndex) => {
                  const column = display.columns[cellIndex];
                  return (
                    <View key={cell.key} style={[styles.baseCell, column.width === 'xl' ? styles.cellXl : null]}>
                      <Text
                        style={[
                          styles.cellText,
                          cell.editable ? styles.cellEditable : null,
                          column.align === 'right' ? styles.alignRight : column.align === 'center' ? styles.alignCenter : null,
                        ]}
                        numberOfLines={compact ? 1 : 2}
                      >
                        {formatGridCellValue(cell.value, column.dataType || cell.dataType, cell.display) || ' '}
                      </Text>
                    </View>
                  );
                })}
              </View>
            ))}
          </View>
        </ScrollView>
      )}

      {hiddenRowCount > 0 ? (
        <Text style={styles.moreRowsText}>{`+${hiddenRowCount} more rows`}</Text>
      ) : null}
    </View>
  );
}

function Badge({ children }: { children: React.ReactNode }) {
  return (
    <View style={styles.badge}>
      <Text style={styles.badgeText}>{children}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    padding: spacing.md,
    gap: spacing.md,
  },
  cardCompact: {
    padding: spacing.sm,
    gap: spacing.sm,
  },
  header: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  headerText: {
    flex: 1,
    minWidth: 0,
    gap: spacing.sm,
  },
  title: {
    ...typography.bodyStrong,
    color: colors.foreground,
    fontWeight: '700',
  },
  badges: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing.xs,
  },
  badge: {
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondary,
    paddingHorizontal: spacing.sm,
    paddingVertical: 6,
  },
  badgeText: {
    ...typography.caption,
    color: colors.mutedForeground,
  },
  tableWrap: {
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    overflow: 'hidden',
  },
  tableHeaderRow: {
    flexDirection: 'row',
    backgroundColor: colors.secondary,
  },
  tableRow: {
    flexDirection: 'row',
    backgroundColor: colors.card,
  },
  indexCell: {
    width: 44,
    minWidth: 44,
    borderRightWidth: 1,
    borderBottomWidth: 1,
    borderColor: colors.border,
    justifyContent: 'center',
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.sm,
    backgroundColor: colors.secondarySoft,
  },
  headerCell: {
    backgroundColor: colors.secondary,
  },
  baseCell: {
    width: 132,
    minWidth: 132,
    borderRightWidth: 1,
    borderBottomWidth: 1,
    borderColor: colors.border,
    justifyContent: 'center',
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.sm,
  },
  cellXl: {
    width: 180,
    minWidth: 180,
  },
  headerCellText: {
    ...typography.caption,
    color: colors.mutedForeground,
    textTransform: 'uppercase',
    letterSpacing: 0.6,
  },
  indexCellText: {
    ...typography.caption,
    color: colors.mutedForeground,
  },
  cellText: {
    ...typography.mono,
    color: colors.foreground,
    fontFamily: MONO_FONT,
  },
  cellEditable: {
    color: colors.info,
  },
  alignRight: {
    textAlign: 'right',
  },
  alignCenter: {
    textAlign: 'center',
  },
  emptyWrap: {
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondary,
    padding: spacing.lg,
    alignItems: 'center',
  },
  emptyText: {
    ...typography.body,
    color: colors.mutedForeground,
  },
  moreRowsText: {
    ...typography.caption,
    color: colors.mutedForeground,
  },
  invalidWrap: {
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.rejectBorder,
    backgroundColor: colors.rejectSoft,
    padding: spacing.md,
    gap: spacing.sm,
  },
  invalidWrapCompact: {
    padding: spacing.sm,
  },
  invalidTitle: {
    ...typography.bodyStrong,
    color: colors.reject,
  },
  invalidBody: {
    ...typography.body,
    color: colors.foreground,
  },
});

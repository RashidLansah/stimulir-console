import React, { useMemo } from 'react';
import {
  View,
  Text,
  TouchableOpacity,
  StyleSheet,
  ActivityIndicator,
} from 'react-native';
import { colors, radii, spacing, typography } from '../lib/theme';

/* ------------------------------------------------------------------ */
/*  Type definitions — match the desktop RuntimeExtAppCard contract    */
/* ------------------------------------------------------------------ */

export interface ExtAppCard {
  cardId: string;
  type:
    | 'business_profile_confirm'
    | 'plan_selection'
    | 'integration_connect'
    | 'domain_preferences'
    | 'enter_workspace'
    | 'pending_confirmation'
    | 'task_detail_edit'
    | 'batch_approval_summary'
    | 'sync_status'
    | 'worker_dispatch_progress';
  status: 'pending' | 'in_progress' | 'complete' | 'failed' | 'dismissed';
  title: string;
  payload: Record<string, unknown>;
  resumeToken?: string | null;
  requiresConfirmation?: boolean | null;
}

export interface RuntimeExtAppCard extends ExtAppCard {
  invocationId: string;
  scope: Record<string, unknown>;
  /** Chain identifier — cards sharing the same chainId form a multi-step sequence. */
  chainId?: string | null;
}

export interface ExtAppCardHostProps {
  cards: RuntimeExtAppCard[];
  onConfirm?: (card: RuntimeExtAppCard) => void;
  onDismiss?: (card: RuntimeExtAppCard) => void;
}

/* ------------------------------------------------------------------ */
/*  Helpers                                                            */
/* ------------------------------------------------------------------ */

function runtimeCardKey(card: RuntimeExtAppCard): string {
  return `${card.invocationId}:${card.cardId}`;
}

function statusLabel(status: RuntimeExtAppCard['status']): string {
  return status.replace('_', ' ').toUpperCase();
}

function statusBadgeColors(status: RuntimeExtAppCard['status']): {
  bg: string;
  text: string;
} {
  switch (status) {
    case 'complete':
      return { bg: colors.successSoft, text: colors.success };
    case 'failed':
      return { bg: colors.rejectSoft, text: colors.reject };
    case 'dismissed':
      return { bg: colors.secondary, text: colors.mutedForeground };
    case 'in_progress':
      return { bg: colors.warningSoft, text: colors.warning };
    default:
      return { bg: colors.secondary, text: colors.mutedForeground };
  }
}

function isTerminalStatus(status: RuntimeExtAppCard['status']): boolean {
  return status === 'complete' || status === 'failed' || status === 'dismissed';
}

function stepNumber(card: RuntimeExtAppCard): number {
  const raw = card.payload?.step_number;
  if (typeof raw === 'number' && Number.isFinite(raw)) return raw;
  return 0;
}

/** True when the card type expects confirm/dismiss buttons. */
function isActionable(card: RuntimeExtAppCard): boolean {
  return (
    card.type === 'pending_confirmation' ||
    card.type === 'integration_connect'
  );
}

/* ------------------------------------------------------------------ */
/*  Grouping — mirrors desktop logic                                   */
/* ------------------------------------------------------------------ */

interface CardGroup {
  type: 'single' | 'chain';
  chainId: string | null;
  cards: RuntimeExtAppCard[];
}

function groupCardsByChain(cards: RuntimeExtAppCard[]): CardGroup[] {
  const chainMap = new Map<string, RuntimeExtAppCard[]>();
  const singles: RuntimeExtAppCard[] = [];

  for (const card of cards) {
    const cid = card.chainId;
    if (cid) {
      const existing = chainMap.get(cid);
      if (existing) {
        existing.push(card);
      } else {
        chainMap.set(cid, [card]);
      }
    } else {
      singles.push(card);
    }
  }

  const groups: CardGroup[] = [];

  for (const [chainId, chainCards] of chainMap.entries()) {
    if (chainCards.length === 1) {
      singles.push(chainCards[0]);
    } else {
      groups.push({ type: 'chain', chainId, cards: chainCards });
    }
  }

  for (const card of singles) {
    groups.push({ type: 'single', chainId: null, cards: [card] });
  }

  groups.sort((a, b) => {
    const aTitle = a.cards[0]?.title || '';
    const bTitle = b.cards[0]?.title || '';
    return aTitle.localeCompare(bTitle);
  });

  return groups;
}

/* ------------------------------------------------------------------ */
/*  SingleCardView                                                     */
/* ------------------------------------------------------------------ */

interface SingleCardViewProps {
  card: RuntimeExtAppCard;
  onConfirm?: (card: RuntimeExtAppCard) => void;
  onDismiss?: (card: RuntimeExtAppCard) => void;
  suppressActions?: boolean;
}

function SingleCardView({
  card,
  onConfirm,
  onDismiss,
  suppressActions = false,
}: SingleCardViewProps) {
  const badge = statusBadgeColors(card.status);
  const showActions = !suppressActions && isActionable(card) && !isTerminalStatus(card.status);

  return (
    <View style={styles.card}>
      {/* Header row */}
      <View style={styles.cardHeader}>
        <View style={styles.cardTitleRow}>
          <Text style={styles.cardTitle} numberOfLines={2}>
            {card.title}
          </Text>
          <View style={[styles.statusBadge, { backgroundColor: badge.bg }]}>
            <Text style={[styles.statusBadgeText, { color: badge.text }]}>
              {statusLabel(card.status)}
            </Text>
          </View>
        </View>

        {!suppressActions && onDismiss ? (
          <TouchableOpacity
            onPress={() => onDismiss(card)}
            style={styles.dismissButton}
            accessibilityLabel={`Dismiss ${card.title}`}
            accessibilityRole="button"
          >
            <Text style={styles.dismissButtonText}>X</Text>
          </TouchableOpacity>
        ) : null}
      </View>

      {/* Card type indicator */}
      <Text style={styles.cardType}>
        {card.type.replace(/_/g, ' ')}
      </Text>

      {/* In-progress spinner */}
      {card.status === 'in_progress' ? (
        <View style={styles.progressRow}>
          <ActivityIndicator size="small" color={colors.primary} />
          <Text style={styles.progressText}>Processing...</Text>
        </View>
      ) : null}

      {/* Action buttons */}
      {showActions ? (
        <View style={styles.actionsRow}>
          {onConfirm && card.type === 'pending_confirmation' ? (
            <TouchableOpacity
              onPress={() => onConfirm(card)}
              style={styles.confirmButton}
              accessibilityLabel={`Confirm ${card.title}`}
              accessibilityRole="button"
            >
              <Text style={styles.confirmButtonText}>Confirm</Text>
            </TouchableOpacity>
          ) : null}
          {onDismiss ? (
            <TouchableOpacity
              onPress={() => onDismiss(card)}
              style={styles.secondaryButton}
              accessibilityLabel={`Dismiss ${card.title}`}
              accessibilityRole="button"
            >
              <Text style={styles.secondaryButtonText}>Dismiss</Text>
            </TouchableOpacity>
          ) : null}
        </View>
      ) : null}
    </View>
  );
}

/* ------------------------------------------------------------------ */
/*  ChainGroupView — multi-step card sequence for mobile               */
/* ------------------------------------------------------------------ */

interface ChainGroupViewProps {
  cards: RuntimeExtAppCard[];
  chainId: string;
  onConfirm?: (card: RuntimeExtAppCard) => void;
  onDismiss?: (card: RuntimeExtAppCard) => void;
}

function ChainGroupView({ cards, chainId, onConfirm, onDismiss }: ChainGroupViewProps) {
  const sortedCards = useMemo(
    () =>
      [...cards].sort((a, b) => {
        const stepDiff = stepNumber(a) - stepNumber(b);
        if (stepDiff !== 0) return stepDiff;
        return a.cardId.localeCompare(b.cardId);
      }),
    [cards],
  );

  const activeIndex = useMemo(() => {
    const idx = sortedCards.findIndex((c) => !isTerminalStatus(c.status));
    return idx >= 0 ? idx : sortedCards.length - 1;
  }, [sortedCards]);

  const completedCount = sortedCards.filter((c) => isTerminalStatus(c.status)).length;

  return (
    <View style={styles.chainContainer}>
      {/* Chain header */}
      <View style={styles.chainHeader}>
        <Text style={styles.chainHeaderText}>Multi-step flow</Text>
        <Text style={styles.chainProgress}>
          {completedCount}/{sortedCards.length} complete
        </Text>
      </View>

      {/* Steps */}
      {sortedCards.map((card, index) => {
        const isCompleted = isTerminalStatus(card.status);
        const isActive = index === activeIndex;
        const isLast = index === sortedCards.length - 1;
        const num = index + 1;

        return (
          <View key={runtimeCardKey(card)} style={styles.stepRow}>
            {/* Step indicator */}
            <View style={styles.stepIndicatorColumn}>
              <View
                style={[
                  styles.stepCircle,
                  isCompleted && card.status === 'complete'
                    ? styles.stepCircleComplete
                    : isCompleted && card.status === 'failed'
                      ? styles.stepCircleFailed
                      : isCompleted
                        ? styles.stepCircleDismissed
                        : isActive
                          ? styles.stepCircleActive
                          : styles.stepCirclePending,
                ]}
              >
                <Text
                  style={[
                    styles.stepCircleText,
                    (isCompleted || isActive) ? styles.stepCircleTextLight : null,
                  ]}
                >
                  {isCompleted && card.status === 'complete'
                    ? '\u2713'
                    : isCompleted && card.status === 'failed'
                      ? '\u2717'
                      : String(num)}
                </Text>
              </View>
              {!isLast ? (
                <View
                  style={[
                    styles.stepConnector,
                    isCompleted ? styles.stepConnectorDone : styles.stepConnectorPending,
                  ]}
                />
              ) : null}
            </View>

            {/* Card content */}
            <View
              style={[
                styles.stepContent,
                isCompleted && !isActive ? styles.stepContentDimmed : null,
              ]}
            >
              <SingleCardView
                card={card}
                onConfirm={onConfirm}
                onDismiss={onDismiss}
                suppressActions={!isActive}
              />
            </View>
          </View>
        );
      })}
    </View>
  );
}

/* ------------------------------------------------------------------ */
/*  ExtAppCardHost — main exported component                           */
/* ------------------------------------------------------------------ */

export function ExtAppCardHost({ cards, onConfirm, onDismiss }: ExtAppCardHostProps) {
  const groups = useMemo(() => groupCardsByChain(cards), [cards]);

  if (groups.length === 0) return null;

  return (
    <View style={styles.host}>
      {groups.map((group) => {
        if (group.type === 'chain' && group.chainId) {
          return (
            <ChainGroupView
              key={`chain:${group.chainId}`}
              cards={group.cards}
              chainId={group.chainId}
              onConfirm={onConfirm}
              onDismiss={onDismiss}
            />
          );
        }

        const card = group.cards[0];
        return (
          <SingleCardView
            key={runtimeCardKey(card)}
            card={card}
            onConfirm={onConfirm}
            onDismiss={onDismiss}
          />
        );
      })}
    </View>
  );
}

/* ------------------------------------------------------------------ */
/*  Styles                                                             */
/* ------------------------------------------------------------------ */

const styles = StyleSheet.create({
  host: {
    gap: spacing.md,
    paddingHorizontal: spacing.lg,
    paddingTop: spacing.lg,
  },

  /* ---- Single card ---- */
  card: {
    backgroundColor: colors.card,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.lg,
    gap: spacing.sm,
  },
  cardHeader: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  cardTitleRow: {
    flex: 1,
    flexDirection: 'row',
    flexWrap: 'wrap',
    alignItems: 'center',
    gap: spacing.sm,
  },
  cardTitle: {
    ...typography.bodyStrong,
    color: colors.foreground,
  },
  statusBadge: {
    borderRadius: radii.pill,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.xxs,
  },
  statusBadgeText: {
    fontSize: 9,
    fontWeight: '700',
    letterSpacing: 0.5,
  },
  cardType: {
    ...typography.caption,
    color: colors.mutedForeground,
    textTransform: 'capitalize',
  },
  progressRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
  },
  progressText: {
    ...typography.caption,
    color: colors.mutedForeground,
  },
  dismissButton: {
    width: 28,
    height: 28,
    borderRadius: radii.xs,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    alignItems: 'center',
    justifyContent: 'center',
  },
  dismissButtonText: {
    fontSize: 12,
    fontWeight: '600',
    color: colors.mutedForeground,
  },
  actionsRow: {
    flexDirection: 'row',
    gap: spacing.sm,
    marginTop: spacing.sm,
  },
  confirmButton: {
    backgroundColor: colors.primary,
    borderRadius: radii.sm,
    paddingHorizontal: spacing.lg,
    paddingVertical: spacing.sm,
    alignItems: 'center',
    justifyContent: 'center',
  },
  confirmButtonText: {
    ...typography.bodyStrong,
    color: colors.primaryForeground,
  },
  secondaryButton: {
    backgroundColor: colors.secondary,
    borderRadius: radii.sm,
    paddingHorizontal: spacing.lg,
    paddingVertical: spacing.sm,
    alignItems: 'center',
    justifyContent: 'center',
  },
  secondaryButtonText: {
    ...typography.bodyStrong,
    color: colors.mutedForeground,
  },

  /* ---- Chain group ---- */
  chainContainer: {
    backgroundColor: colors.card,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.lg,
    gap: spacing.sm,
  },
  chainHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    marginBottom: spacing.xs,
  },
  chainHeaderText: {
    ...typography.caption,
    color: colors.mutedForeground,
    textTransform: 'uppercase',
    letterSpacing: 0.5,
  },
  chainProgress: {
    fontSize: 11,
    color: colors.mutedForeground,
  },

  /* ---- Step indicator ---- */
  stepRow: {
    flexDirection: 'row',
    gap: spacing.md,
  },
  stepIndicatorColumn: {
    alignItems: 'center',
    width: 24,
  },
  stepCircle: {
    width: 24,
    height: 24,
    borderRadius: 12,
    alignItems: 'center',
    justifyContent: 'center',
  },
  stepCircleComplete: {
    backgroundColor: colors.success,
  },
  stepCircleFailed: {
    backgroundColor: colors.reject,
  },
  stepCircleDismissed: {
    backgroundColor: colors.mutedForeground,
  },
  stepCircleActive: {
    backgroundColor: colors.primary,
    borderWidth: 2,
    borderColor: colors.primary,
  },
  stepCirclePending: {
    backgroundColor: colors.secondary,
  },
  stepCircleText: {
    fontSize: 11,
    fontWeight: '700',
    color: colors.mutedForeground,
  },
  stepCircleTextLight: {
    color: colors.primaryForeground,
  },
  stepConnector: {
    width: 2,
    flex: 1,
    minHeight: 12,
    marginVertical: spacing.xxs,
  },
  stepConnectorDone: {
    backgroundColor: colors.primary,
    opacity: 0.3,
  },
  stepConnectorPending: {
    backgroundColor: colors.border,
  },
  stepContent: {
    flex: 1,
    marginBottom: spacing.sm,
  },
  stepContentDimmed: {
    opacity: 0.6,
  },
});

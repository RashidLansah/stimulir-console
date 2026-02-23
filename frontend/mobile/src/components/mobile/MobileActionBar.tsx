import React from 'react';
import { StyleSheet, Text, TouchableOpacity, View, useWindowDimensions } from 'react-native';

import { colors, mobileMetrics, radii, spacing } from '../../lib/theme';
import { Icon, type IconName } from './Icon';

export function MobileActionBar({
  onReject,
  onSkip,
  onContext,
  onApprove,
  compact,
  disabled,
}: {
  onReject: () => void;
  onSkip: () => void;
  onContext: () => void;
  onApprove: () => void;
  compact?: boolean;
  disabled?: boolean;
}) {
  const { width } = useWindowDimensions();
  const isCompact = compact ?? width <= 440;
  const isTiny = width <= 360;

  return (
    <View style={[styles.root, isCompact && styles.rootCompact]}>
      <ActionButton tone="reject" label="Reject" onPress={onReject} iconName="x" compact={isCompact} tiny={isTiny} disabled={disabled} />
      <ActionButton tone="skip" label="Skip" onPress={onSkip} iconName="skip-forward" compact={isCompact} tiny={isTiny} disabled={disabled} />
      <ActionButton tone="context" label="Context" onPress={onContext} iconName="message-square" compact={isCompact} tiny={isTiny} disabled={disabled} />
      <ActionButton tone="approve" label="Approve" onPress={onApprove} iconName="check" compact={isCompact} tiny={isTiny} disabled={disabled} />
    </View>
  );
}

function ActionButton({
  tone,
  label,
  onPress,
  iconName,
  compact,
  tiny,
  disabled,
}: {
  tone: 'reject' | 'skip' | 'context' | 'approve';
  label: string;
  onPress: () => void;
  iconName: IconName;
  compact: boolean;
  tiny: boolean;
  disabled?: boolean;
}) {
  const tint =
    tone === 'reject'
      ? colors.reject
      : tone === 'approve'
        ? colors.success
        : tone === 'context'
          ? colors.info
          : colors.foreground;

  return (
    <TouchableOpacity
      onPress={onPress}
      disabled={disabled}
      activeOpacity={0.88}
      style={[
        styles.button,
        compact && styles.buttonCompact,
        tiny && styles.buttonTiny,
        tone === 'reject' && styles.reject,
        tone === 'skip' && styles.skip,
        tone === 'context' && styles.context,
        tone === 'approve' && styles.approve,
        disabled && styles.disabled,
      ]}
    >
      <Icon name={iconName} size={compact ? 18 : 20} color={tint} style={styles.icon} />
      <Text style={[styles.label, compact && styles.labelCompact, { color: tint }]}>{label}</Text>
    </TouchableOpacity>
  );
}

const styles = StyleSheet.create({
  root: {
    flexDirection: 'row',
    gap: spacing.sm,
    paddingHorizontal: spacing.md,
    paddingTop: spacing.sm,
    paddingBottom: spacing.sm,
    borderTopWidth: 1,
    borderTopColor: colors.border,
    backgroundColor: colors.card,
  },
  rootCompact: {
    gap: spacing.xs,
    paddingHorizontal: spacing.sm,
    paddingTop: spacing.xs,
    paddingBottom: spacing.xs,
  },
  button: {
    flex: 1,
    height: mobileMetrics.actionButtonHeight,
    borderRadius: radii.lg,
    borderWidth: 1,
    alignItems: 'center',
    justifyContent: 'center',
    gap: spacing.xs,
  },
  buttonCompact: {
    height: 64,
    borderRadius: radii.md,
  },
  buttonTiny: {
    height: 60,
  },
  reject: {
    backgroundColor: colors.rejectSoft,
    borderColor: colors.rejectBorder,
  },
  skip: {
    backgroundColor: colors.secondarySoft,
    borderColor: colors.border,
  },
  context: {
    backgroundColor: colors.infoSoft,
    borderColor: colors.infoBorder,
  },
  approve: {
    backgroundColor: colors.successSoft,
    borderColor: colors.successBorder,
  },
  label: {
    fontSize: 12,
    fontWeight: '600',
    lineHeight: 16,
  },
  labelCompact: {
    fontSize: 11,
    lineHeight: 14,
  },
  icon: {
    marginBottom: 1,
  },
  disabled: {
    opacity: 0.5,
  },
});

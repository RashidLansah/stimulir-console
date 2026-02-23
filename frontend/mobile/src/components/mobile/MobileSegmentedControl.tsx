import React from 'react';
import { StyleSheet, Text, TouchableOpacity, View, type ViewStyle } from 'react-native';

import { colors, mobileMetrics, radii, spacing, typography } from '../../lib/theme';

type SegmentItem<T extends string> = {
  value: T;
  label: string;
  icon?: React.ReactNode;
  iconOnly?: boolean;
};

export function MobileSegmentedControl<T extends string>({
  value,
  onChange,
  items,
  style,
  compact = false,
}: {
  value: T;
  onChange: (next: T) => void;
  items: SegmentItem<T>[];
  style?: ViewStyle;
  compact?: boolean;
}) {
  const allIconOnly = items.every((item) => item.iconOnly);

  return (
    <View style={[styles.root, compact && styles.rootCompact, allIconOnly && styles.rootAllIconOnly, style]}>
      {items.map((item) => {
        const active = item.value === value;
        return (
          <TouchableOpacity
            key={item.value}
            style={[
              styles.item,
              !allIconOnly && styles.itemFlex,
              compact && styles.itemCompact,
              item.iconOnly && styles.itemIconOnly,
              compact && item.iconOnly && styles.itemIconOnlyCompact,
              allIconOnly && styles.itemAllIconOnly,
              active ? styles.itemActive : styles.itemInactive,
            ]}
            onPress={() => onChange(item.value)}
            accessibilityLabel={item.label}
            accessibilityRole="button"
          >
            {item.icon ? <View style={styles.icon}>{item.icon}</View> : null}
            {!item.iconOnly ? (
              <Text style={[styles.label, active ? styles.labelActive : styles.labelInactive]}>{item.label}</Text>
            ) : null}
          </TouchableOpacity>
        );
      })}
    </View>
  );
}

const styles = StyleSheet.create({
  root: {
    flexDirection: 'row',
    minHeight: mobileMetrics.segmentedControlHeight,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    padding: 3,
    gap: spacing.xxs,
  },
  rootCompact: {
    minHeight: 40,
    paddingVertical: 3,
    paddingHorizontal: 3,
  },
  rootAllIconOnly: {
    justifyContent: 'space-evenly',
    gap: 0,
  },
  item: {
    borderRadius: radii.sm,
    minHeight: 40,
    alignSelf: 'stretch',
    paddingHorizontal: spacing.sm,
    alignItems: 'center',
    justifyContent: 'center',
    flexDirection: 'row',
    gap: spacing.xs,
  },
  itemFlex: {
    flex: 1,
  },
  itemCompact: {
    minHeight: 24,
    gap: spacing.xxs,
  },
  itemIconOnly: {
    width: mobileMetrics.segmentedIconButtonWidth,
    paddingHorizontal: 0,
  },
  itemIconOnlyCompact: {
    width: 26,
  },
  itemAllIconOnly: {
    flexShrink: 0,
  },
  itemActive: {
    backgroundColor: colors.secondary,
  },
  itemInactive: {
    backgroundColor: 'transparent',
  },
  label: {
    ...typography.caption,
  },
  labelActive: {
    color: colors.foreground,
    fontWeight: '600',
  },
  labelInactive: {
    color: colors.mutedForeground,
    fontWeight: '600',
  },
  icon: {
    alignItems: 'center',
    justifyContent: 'center',
  },
});

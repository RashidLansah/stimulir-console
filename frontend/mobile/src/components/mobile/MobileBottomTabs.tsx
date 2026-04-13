import React from 'react';
import { StyleSheet, Text, TouchableOpacity, View, useWindowDimensions } from 'react-native';

import { colors, mobileMetrics, radii, spacing } from '../../lib/theme';
import { Icon, type IconName } from './Icon';

export type BottomTabKey = 'home' | 'inbox' | 'live' | 'more';

export function MobileBottomTabs({
  active,
  onNavigate,
  liveActive = false,
  showHome = true,
}: {
  active: BottomTabKey;
  onNavigate: (next: BottomTabKey) => void;
  liveActive?: boolean;
  showHome?: boolean;
}) {
  const { width } = useWindowDimensions();
  const compact = width <= 440;
  const tiny = width <= 360;

  return (
    <View style={[styles.root, compact && styles.rootCompact, tiny && styles.rootTiny]}>
      <TabButton active={active === 'inbox'} compact={compact} label="Inbox" iconName="message-square-text" onPress={() => onNavigate('inbox')} />
      {showHome ? (
        <TabButton active={active === 'home'} compact={compact} label="Task" iconName="clipboard" onPress={() => onNavigate('home')} />
      ) : null}
      <TabButton active={active === 'live'} compact={compact} label="Workers" iconName="bot" liveActive={liveActive} onPress={() => onNavigate('live')} />
      <TabButton active={active === 'more'} compact={compact} label="More" iconName="more-horizontal" onPress={() => onNavigate('more')} />
    </View>
  );
}

function TabButton({
  active,
  label,
  iconName,
  compact,
  liveActive,
  onPress,
}: {
  active: boolean;
  label: string;
  iconName: IconName;
  compact: boolean;
  liveActive?: boolean;
  onPress: () => void;
}) {
  const tint = active ? colors.foreground : colors.mutedForeground;
  const liveTint = liveActive && !active ? colors.success : tint;
  return (
    <TouchableOpacity style={[styles.tab, active && styles.tabActive]} onPress={onPress} hitSlop={6}>
      <Icon name={iconName} size={20} color={liveTint} style={styles.icon} />
      <Text style={[styles.label, compact && styles.labelCompact, { color: liveTint }]}>{label}</Text>
    </TouchableOpacity>
  );
}

const styles = StyleSheet.create({
  root: {
    height: mobileMetrics.bottomTabsHeight,
    borderTopWidth: 1,
    borderTopColor: colors.border,
    backgroundColor: colors.card,
    flexDirection: 'row',
    paddingHorizontal: spacing.sm,
    paddingTop: spacing.xs,
  },
  rootCompact: {
    height: 70,
    paddingHorizontal: spacing.xs,
    paddingTop: spacing.xxs,
  },
  rootTiny: {
    height: 66,
  },
  tab: {
    flex: 1,
    height: mobileMetrics.bottomTabsHeight - 14,
    borderRadius: radii.sm,
    alignItems: 'center',
    justifyContent: 'center',
    gap: spacing.xs,
  },
  tabActive: {
    backgroundColor: colors.secondary,
  },
  icon: {
    marginBottom: 1,
  },
  label: {
    fontSize: 12,
    lineHeight: 16,
    fontWeight: '600',
  },
  labelCompact: {
    fontSize: 11,
    lineHeight: 14,
  },
});

import React from 'react';
import { StyleSheet, Text, TouchableOpacity, View } from 'react-native';

import { colors, radii, spacing } from '../../lib/theme';

export function StatusChip({
  label,
  value,
  active,
  onPress,
}: {
  label: string;
  value: number;
  active?: boolean;
  onPress?: () => void;
}) {
  const body = (
    <View style={[styles.chip, active ? styles.chipActive : styles.chipInactive]}>
      <Text style={[styles.value, active ? styles.activeText : styles.inactiveText]}>{value}</Text>
      <Text style={[styles.label, active ? styles.activeText : styles.inactiveText]}>{label}</Text>
    </View>
  );
  if (!onPress) return body;
  return (
    <TouchableOpacity onPress={onPress}>
      {body}
    </TouchableOpacity>
  );
}

const styles = StyleSheet.create({
  chip: {
    minHeight: 34,
    borderRadius: radii.sm,
    borderWidth: 1,
    paddingHorizontal: 11,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
  },
  chipActive: {
    backgroundColor: colors.warningSoft,
    borderColor: colors.warningBorder,
  },
  chipInactive: {
    backgroundColor: colors.infoSoft,
    borderColor: colors.infoBorder,
  },
  value: {
    fontSize: 12,
    lineHeight: 16,
    fontWeight: '700',
    opacity: 0.8,
  },
  label: {
    fontSize: 12,
    lineHeight: 16,
    fontWeight: '700',
  },
  activeText: {
    color: colors.warning,
  },
  inactiveText: {
    color: colors.info,
  },
});

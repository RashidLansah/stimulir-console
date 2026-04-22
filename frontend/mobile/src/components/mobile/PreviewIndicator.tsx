import React from 'react';
import { StyleSheet, View, type StyleProp, type ViewStyle } from 'react-native';

import { colors, radii } from '../../lib/theme';
import { Icon } from './Icon';

export function PreviewIndicator({
  style,
  size = 18,
  iconSize = 10,
}: {
  style?: StyleProp<ViewStyle>;
  size?: number;
  iconSize?: number;
}) {
  return (
    <View
      accessibilityLabel="Preview"
      style={[styles.root, { width: size, height: size }, style]}
    >
      <Icon name="eye" size={iconSize} color={colors.mutedForeground} strokeWidth={1.9} />
    </View>
  );
}

const styles = StyleSheet.create({
  root: {
    alignItems: 'center',
    justifyContent: 'center',
    flexShrink: 0,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.xs,
    backgroundColor: colors.secondarySoft,
  },
});

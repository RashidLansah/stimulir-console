import React from 'react';
import {
  Modal,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TouchableOpacity,
  type GestureResponderEvent,
  View,
} from 'react-native';

import { colors, radii, spacing, typography } from '../../lib/theme';
import { Icon } from './Icon';

export type BusinessSheetProfile = {
  id: string;
  name: string;
  industry?: string | null;
};

export function BusinessSheet({
  visible,
  profiles,
  selectedProfileId,
  compact,
  short,
  onSelectProfile,
  onClose,
}: {
  visible: boolean;
  profiles: BusinessSheetProfile[];
  selectedProfileId: string | null;
  compact: boolean;
  short: boolean;
  onSelectProfile: (id: string) => void;
  onClose: () => void;
}) {
  const stopSheetDismiss = (event: GestureResponderEvent) => {
    event.stopPropagation();
  };

  return (
    <Modal visible={visible} transparent animationType="slide" presentationStyle="overFullScreen" onRequestClose={onClose}>
      <Pressable style={styles.sheetBackdrop} onPress={onClose}>
        <Pressable
          style={[styles.sheet, compact && styles.sheetCompact, short && styles.sheetShort]}
          onPress={stopSheetDismiss}
        >
          <View style={[styles.sheetHeader, compact && styles.sheetHeaderCompact]}>
            <View style={styles.sheetHeadingWrap}>
              <View style={styles.sheetTitleRow}>
                <Icon name="building-2" size={15} color={colors.mutedForeground} />
                <Text style={styles.sheetTitle}>Business</Text>
              </View>
              <Text style={styles.sheetSubtitle}>Switch company profile</Text>
            </View>
            <TouchableOpacity style={styles.sheetClose} onPress={onClose}>
              <Icon name="x" size={16} color={colors.foreground} />
            </TouchableOpacity>
          </View>

          <ScrollView contentContainerStyle={[styles.sheetBody, compact && styles.sheetBodyCompact]}>
            {profiles.length === 0 ? (
              <View style={styles.profileEmptyCard}>
                <Text style={styles.profileEmptyTitle}>No business profiles</Text>
                <Text style={styles.profileEmptyText}>Create or join a business profile to load workspace tasks.</Text>
              </View>
            ) : null}

            {profiles.map((profile) => {
              const active = profile.id === selectedProfileId;
              return (
                <TouchableOpacity
                  key={profile.id}
                  style={[styles.profileCard, active && styles.profileCardActive]}
                  onPress={() => onSelectProfile(profile.id)}
                >
                  <View style={{ flex: 1 }}>
                    <Text style={styles.profileName}>{profile.name}</Text>
                    <Text style={styles.profileIndustry}>{profile.industry || 'Technology'}</Text>
                  </View>
                  {active ? <Icon name="check" size={16} color={colors.foreground} /> : null}
                </TouchableOpacity>
              );
            })}
          </ScrollView>
        </Pressable>
      </Pressable>
    </Modal>
  );
}

const styles = StyleSheet.create({
  sheetBackdrop: { flex: 1, backgroundColor: colors.overlaySoft, justifyContent: 'flex-end' },
  sheet: {
    maxHeight: '72%',
    borderTopLeftRadius: radii.xl,
    borderTopRightRadius: radii.xl,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    overflow: 'hidden',
  },
  sheetCompact: { maxHeight: '76%' },
  sheetShort: { maxHeight: '82%' },
  sheetHeader: {
    minHeight: 72,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
    paddingHorizontal: spacing.md,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  sheetHeaderCompact: {
    minHeight: 64,
  },
  sheetHeadingWrap: {
    flex: 1,
    minWidth: 0,
  },
  sheetTitleRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
  },
  sheetTitle: { ...typography.h3, color: colors.foreground },
  sheetSubtitle: { ...typography.caption, color: colors.mutedForeground, marginTop: 2 },
  sheetClose: {
    width: 40,
    height: 40,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    alignItems: 'center',
    justifyContent: 'center',
  },
  sheetBody: { padding: spacing.md, gap: spacing.sm, paddingBottom: spacing.xxl },
  sheetBodyCompact: { padding: spacing.sm, paddingBottom: spacing.xl, gap: spacing.xs },
  profileCard: {
    flexDirection: 'row',
    alignItems: 'center',
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    padding: spacing.md,
  },
  profileCardActive: { borderColor: colors.primary, backgroundColor: colors.accent },
  profileName: { ...typography.h3, color: colors.foreground, lineHeight: 30 },
  profileIndustry: { ...typography.body, color: colors.mutedForeground },
  profileEmptyCard: {
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondarySoft,
    padding: spacing.md,
    gap: spacing.xs,
  },
  profileEmptyTitle: { ...typography.bodyStrong, color: colors.foreground },
  profileEmptyText: { ...typography.caption, color: colors.mutedForeground },
});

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

import type { OpsDomain } from '../../lib/ops-domain';
import { colors, radii, spacing, typography } from '../../lib/theme';
import { Icon } from './Icon';

export type BusinessSheetProfile = {
  id: string;
  name: string;
  industry?: string | null;
};

export type BusinessSheetWorkspaceOption = {
  value: OpsDomain;
  label: string;
  preview?: boolean;
};

export function BusinessSheet({
  visible,
  profiles,
  selectedProfileId,
  opsDomain,
  workspaceOptions,
  compact,
  short,
  onSelectProfile,
  onSelectDomain,
  onClose,
}: {
  visible: boolean;
  profiles: BusinessSheetProfile[];
  selectedProfileId: string | null;
  opsDomain: OpsDomain;
  workspaceOptions: BusinessSheetWorkspaceOption[];
  compact: boolean;
  short: boolean;
  onSelectProfile: (id: string) => void;
  onSelectDomain: (domain: OpsDomain) => void;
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
              <Text style={styles.sheetSubtitle}>Switch company and workspace</Text>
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

            <View style={styles.workspaceBlock}>
              <Text style={styles.workspaceLabel}>OPS WORKSPACE</Text>
              <View style={styles.workspaceRow}>
                {workspaceOptions.map((domain) => {
                  const active = opsDomain === domain.value;
                  return (
                    <TouchableOpacity
                      key={domain.value}
                      style={[styles.workspacePill, compact && styles.workspacePillCompact, active && styles.workspacePillActive]}
                      onPress={() => onSelectDomain(domain.value)}
                    >
                      <View style={styles.workspacePillContent}>
                        <Text style={[styles.workspacePillText, compact && styles.workspacePillTextCompact, active && styles.workspacePillTextActive]}>{domain.label}</Text>
                        {domain.preview ? (
                          <View style={styles.workspacePreviewBadge}>
                            <Text style={styles.workspacePreviewBadgeText}>Preview</Text>
                          </View>
                        ) : null}
                      </View>
                    </TouchableOpacity>
                  );
                })}
              </View>
              <Text style={styles.workspaceHint}>Workspace is part of the company switcher.</Text>
            </View>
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
  workspaceBlock: {
    gap: spacing.sm,
    marginTop: spacing.xs,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondarySoft,
    padding: spacing.md,
  },
  workspaceLabel: {
    ...typography.caption,
    textTransform: 'uppercase',
    color: colors.mutedForeground,
    fontWeight: '700',
    letterSpacing: 0.6,
  },
  workspaceRow: { flexDirection: 'row', gap: spacing.sm },
  workspacePillContent: { flexDirection: 'row', alignItems: 'center', gap: 6 },
  workspacePill: {
    flex: 1,
    minHeight: 42,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    alignItems: 'center',
    justifyContent: 'center',
  },
  workspacePillCompact: {
    minHeight: 38,
    borderRadius: radii.sm,
  },
  workspacePillActive: {
    borderColor: colors.foreground,
    backgroundColor: colors.secondary,
  },
  workspacePillText: { ...typography.bodyStrong, color: colors.mutedForeground },
  workspacePillTextCompact: { fontSize: 12, lineHeight: 16 },
  workspacePillTextActive: { color: colors.foreground, fontWeight: '700' },
  workspacePreviewBadge: {
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondarySoft,
    borderRadius: 999,
    paddingHorizontal: 6,
    paddingVertical: 2,
  },
  workspacePreviewBadgeText: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontSize: 10,
    lineHeight: 12,
    fontWeight: '700',
  },
  workspaceHint: { ...typography.caption, color: colors.mutedForeground },
});

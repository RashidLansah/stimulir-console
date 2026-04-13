import React, { useEffect, useMemo } from 'react';
import { SafeAreaView, ScrollView, StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';

import { useAuth } from '../state/auth';
import { useProfiles } from '../state/profile';
import { useOpsDomain } from '../state/ops-domain';
import { useMonthScope } from '../state/month-scope';
import { colors, radii, spacing, typography } from '../lib/theme';
import type { MoreStackParamList } from '../navigation/types';
import { Icon } from '../components/mobile/Icon';
import { useBusinessAiAccess } from '../hooks/useBusinessAiAccess';

type Nav = NativeStackNavigationProp<MoreStackParamList, 'MoreHome'>;

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

export function MoreScreen() {
  const navigation = useNavigation<Nav>();
  const { signOut } = useAuth();
  const { profiles, selectedProfileId, setSelectedProfileId } = useProfiles();
  const { opsDomain, setOpsDomain } = useOpsDomain();
  const { monthScope, monthScopeMode, setMonthScope, followCurrentMonth } = useMonthScope();
  const {
    availableWorkspaces,
    defaultWorkspace,
    isWorkspaceAccessible,
    getWorkspace,
    loading: aiAccessLoading,
    data: aiAccessData,
  } = useBusinessAiAccess();

  const monthTitle = useMemo(
    () => new Date(monthScope.year, monthScope.month - 1, 1).toLocaleString(undefined, { month: 'long', year: 'numeric' }),
    [monthScope.month, monthScope.year]
  );
  const workspaceOptions = useMemo(
    () =>
      availableWorkspaces.map((value) => ({
        value,
        label: value === 'engineering' ? 'Engineering' : value === 'growth' ? 'Growth' : 'Finance',
        preview: Boolean(getWorkspace(value)?.is_preview),
      })),
    [availableWorkspaces, getWorkspace]
  );

  useEffect(() => {
    if (aiAccessLoading || !aiAccessData) return;
    if (isWorkspaceAccessible(opsDomain)) return;
    void setOpsDomain(defaultWorkspace);
  }, [aiAccessData, aiAccessLoading, defaultWorkspace, isWorkspaceAccessible, opsDomain, setOpsDomain]);

  return (
    <SafeAreaView style={styles.safe}>
      <View style={styles.header}>
        <Text style={styles.title}>More</Text>
        <Text style={styles.subtitle}>Settings & profiles</Text>
      </View>

      <ScrollView contentContainerStyle={styles.scroll}>
        <View style={styles.section}>
          <View style={styles.sectionHead}>
            <Icon name="building-2" size={14} strokeWidth={1.75} color={colors.mutedForeground} />
            <View style={styles.sectionHeadText}>
              <Text style={styles.sectionHeadTitle}>Business</Text>
              <Text style={styles.sectionHeadSub}>Switch company and workspace</Text>
            </View>
            <Text style={styles.sectionCount}>{profiles.length}</Text>
          </View>

          <View style={styles.sectionBody}>
            {profiles.map((profile) => {
              const active = selectedProfileId ? selectedProfileId === profile.id : false;
              return (
                <TouchableOpacity
                  key={profile.id}
                  style={[styles.businessCard, active && styles.businessCardActive]}
                  onPress={() => {
                    void setSelectedProfileId(profile.id);
                  }}
                >
                  <View style={styles.businessCardLeft}>
                    <Text style={styles.businessName} numberOfLines={1}>{profile.name || 'Business'}</Text>
                    <Text style={styles.businessIndustry} numberOfLines={1}>{profile.industry || 'Technology'}</Text>
                  </View>
                  <Icon name="chevron-right" size={16} color={colors.mutedForeground} />
                </TouchableOpacity>
              );
            })}

            {profiles.length === 0 ? (
              <View style={styles.emptyBusinessCard}>
                <Text style={styles.emptyBusinessTitle}>No business profiles yet</Text>
                <Text style={styles.emptyBusinessSub}>Create your first business profile to get started.</Text>
              </View>
            ) : null}

            <View style={styles.workspaceBlock}>
              <Text style={styles.opsLabel}>OPS WORKSPACE</Text>
              <View style={styles.domainRow}>
                {workspaceOptions.map(({ value, label, preview }) => {
                  const active = value === opsDomain;
                  return (
                    <TouchableOpacity
                      key={value}
                      style={[styles.domainPill, active && styles.domainPillActive]}
                      onPress={() => void setOpsDomain(value)}
                    >
                      <View style={styles.domainPillContent}>
                        <Text style={[styles.domainText, active && styles.domainTextActive]}>{label}</Text>
                        {preview ? (
                          <View style={styles.domainPreviewBadge}>
                            <Text style={styles.domainPreviewBadgeText}>Preview</Text>
                          </View>
                        ) : null}
                      </View>
                    </TouchableOpacity>
                  );
                })}
              </View>
              <Text style={styles.domainHint}>Workspace is part of the company switcher.</Text>
            </View>

            <TouchableOpacity style={styles.manageRow} onPress={() => navigation.navigate('ManageProfiles')}>
              <View style={styles.manageRowLeft}>
                <Icon name="settings" size={16} color={colors.mutedForeground} />
                <View>
                  <Text style={styles.manageTitle}>Manage all profiles</Text>
                  <Text style={styles.manageSub}>Integrations, members, domains</Text>
                </View>
              </View>
              <Icon name="chevron-right" size={16} color={colors.mutedForeground} />
            </TouchableOpacity>

            <TouchableOpacity style={styles.addBusinessBtn} onPress={() => navigation.navigate('ManageProfiles', { openCreate: true })}>
              <Icon name="plus" size={16} color={colors.primaryForeground} />
              <Text style={styles.addBusinessText}>Add new business</Text>
            </TouchableOpacity>
          </View>
        </View>

        <View style={styles.section}>
          <View style={styles.sectionHead}>
            <Icon name="calendar" size={16} color={colors.mutedForeground} />
            <View style={styles.sectionHeadText}>
              <Text style={styles.sectionHeadTitle}>Month</Text>
              <Text style={styles.sectionHeadSub}>
                {monthScopeMode === 'auto' ? `Following current month • ${monthTitle}` : monthTitle}
              </Text>
            </View>
            <Text style={styles.monthCode}>
              {monthScope.year}-{String(monthScope.month).padStart(2, '0')}
            </Text>
          </View>

          <View style={styles.sectionBody}>
            <TouchableOpacity
              style={[styles.currentMonthButton, monthScopeMode === 'auto' && styles.currentMonthButtonActive]}
              onPress={() => void followCurrentMonth()}
            >
              <Icon
                name="refresh-cw"
                size={14}
                color={monthScopeMode === 'auto' ? colors.primary : colors.mutedForeground}
              />
              <Text style={[styles.currentMonthButtonText, monthScopeMode === 'auto' && styles.currentMonthButtonTextActive]}>
                Current month
              </Text>
            </TouchableOpacity>
            <View style={styles.monthGrid}>
              {Array.from({ length: 4 }).map((_, rowIdx) => (
                <View key={`month-row-${rowIdx}`} style={styles.monthRow}>
                  {MONTHS.slice(rowIdx * 3, rowIdx * 3 + 3).map((label, colIdx) => {
                    const month = rowIdx * 3 + colIdx + 1;
                    const active = month === monthScope.month;
                    return (
                      <TouchableOpacity
                        key={month}
                        style={[styles.monthCell, active && styles.monthCellActive]}
                        onPress={() => void setMonthScope({ ...monthScope, month })}
                      >
                        <Text style={[styles.monthText, active && styles.monthTextActive]}>{label}</Text>
                      </TouchableOpacity>
                    );
                  })}
                </View>
              ))}
            </View>
          </View>
        </View>

        <View style={styles.section}>
          <View style={styles.sectionBody}>
            <TouchableOpacity style={styles.signOutBtn} onPress={signOut}>
              <Icon name="log-out" size={16} color={colors.reject} />
              <Text style={styles.signOutText}>Sign Out</Text>
            </TouchableOpacity>
          </View>
        </View>
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.background },
  header: {
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
    backgroundColor: colors.card,
    paddingHorizontal: spacing.md,
    paddingTop: spacing.sm,
    paddingBottom: spacing.sm,
  },
  title: { ...typography.bodyStrong, color: colors.foreground, fontSize: 16, lineHeight: 20, fontWeight: '700' },
  subtitle: { ...typography.caption, color: colors.mutedForeground, marginTop: 2, fontWeight: '500' },

  scroll: { paddingHorizontal: spacing.md, paddingVertical: spacing.md, paddingBottom: spacing.xxl + spacing.xl, gap: spacing.md },

  section: {
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    overflow: 'hidden',
  },

  sectionHead: {
    flexDirection: 'row',
    alignItems: 'center',
    paddingHorizontal: spacing.md,
    paddingTop: spacing.md,
    paddingBottom: spacing.xs,
    gap: spacing.sm,
  },
  sectionHeadText: { flex: 1 },
  sectionHeadTitle: { ...typography.bodyStrong, color: colors.foreground, fontSize: 14, lineHeight: 20 },
  sectionHeadSub: { ...typography.caption, color: colors.mutedForeground, marginTop: 1, fontWeight: '500' },
  sectionCount: { ...typography.caption, color: colors.mutedForeground, fontWeight: '700' },
  sectionBody: { padding: spacing.md, gap: spacing.sm },

  businessCard: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm + 2,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
  },
  businessCardActive: {
    borderColor: colors.primary,
    backgroundColor: colors.accent,
  },
  businessCardLeft: { flex: 1 },
  businessName: { ...typography.bodyStrong, color: colors.foreground, fontSize: 15, lineHeight: 20 },
  businessIndustry: { ...typography.caption, color: colors.mutedForeground, marginTop: 1 },
  emptyBusinessCard: {
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.cardSoft,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm + 2,
    gap: spacing.xs,
  },
  emptyBusinessTitle: { ...typography.bodyStrong, color: colors.foreground, fontSize: 14, lineHeight: 20 },
  emptyBusinessSub: { ...typography.caption, color: colors.mutedForeground, fontWeight: '500' },

  workspaceBlock: {
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondarySoft,
    padding: spacing.md,
    gap: spacing.sm,
  },
  opsLabel: {
    ...typography.caption,
    fontWeight: '700',
    letterSpacing: 0.6,
    color: colors.mutedForeground,
    textTransform: 'uppercase',
  },
  domainRow: {
    flexDirection: 'row',
    gap: spacing.sm,
  },
  domainPillContent: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
  },
  domainPill: {
    flex: 1,
    minHeight: 40,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    alignItems: 'center',
    justifyContent: 'center',
  },
  domainPillActive: {
    borderColor: colors.foreground,
    backgroundColor: colors.secondary,
  },
  domainText: { ...typography.caption, color: colors.mutedForeground, fontWeight: '700' },
  domainTextActive: { color: colors.foreground, fontWeight: '700' },
  domainPreviewBadge: {
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondarySoft,
    borderRadius: 999,
    paddingHorizontal: 6,
    paddingVertical: 2,
  },
  domainPreviewBadgeText: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontSize: 10,
    lineHeight: 12,
    fontWeight: '700',
  },
  domainHint: {
    ...typography.caption,
    color: colors.mutedForeground,
    fontWeight: '500',
  },

  manageRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm + 2,
    gap: spacing.sm,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
  },
  manageRowLeft: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, flex: 1 },
  manageTitle: { ...typography.bodyStrong, color: colors.foreground, fontSize: 14, lineHeight: 20 },
  manageSub: { ...typography.caption, color: colors.mutedForeground, marginTop: 1, fontWeight: '500' },

  addBusinessBtn: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: spacing.sm,
    minHeight: 40,
    borderRadius: radii.md,
    backgroundColor: colors.foreground,
  },
  addBusinessText: { ...typography.bodyStrong, color: colors.primaryForeground },

  monthCode: { ...typography.caption, color: colors.mutedForeground, fontWeight: '700' },
  currentMonthButton: {
    minHeight: 38,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.cardSoft,
    paddingHorizontal: spacing.md,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: spacing.xs,
  },
  currentMonthButtonActive: {
    borderColor: colors.primary,
    backgroundColor: colors.accent,
  },
  currentMonthButtonText: {
    ...typography.bodyStrong,
    color: colors.mutedForeground,
    fontSize: 13,
    lineHeight: 18,
  },
  currentMonthButtonTextActive: {
    color: colors.primary,
  },
  monthGrid: {
    gap: spacing.sm,
  },
  monthRow: {
    flexDirection: 'row',
    gap: spacing.sm,
  },
  monthCell: {
    flex: 1,
    minHeight: 36,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    alignItems: 'center',
    justifyContent: 'center',
  },
  monthCellActive: {
    borderColor: colors.foreground,
    backgroundColor: colors.secondary,
  },
  monthText: { ...typography.caption, color: colors.mutedForeground, fontWeight: '700' },
  monthTextActive: { color: colors.foreground, fontWeight: '700' },

  signOutBtn: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: spacing.sm,
    minHeight: 44,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.rejectBorder,
    backgroundColor: colors.rejectSoft,
  },
  signOutText: { ...typography.bodyStrong, color: colors.reject },
});

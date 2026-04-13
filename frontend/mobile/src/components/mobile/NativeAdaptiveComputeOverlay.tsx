import React, { useMemo, useState } from 'react';
import {
  ActivityIndicator,
  type GestureResponderEvent,
  Modal,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TouchableOpacity,
  View,
} from 'react-native';
import { useQuery } from '@tanstack/react-query';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { fetchHybriePeers, type HybriePeer } from '../../lib/api';
import { colors, radii, spacing, typography } from '../../lib/theme';
import { Icon } from './Icon';

const REFRESH_INTERVAL_MS = 10_000;

function peerRoleLabel(role: HybriePeer['role']): string {
  if (role === 'desktop') return 'Desktop';
  if (role === 'mobile') return 'Mobile';
  return 'Cloud';
}

function peerStatusLabel(status: HybriePeer['status']): string {
  if (status === 'online') return 'Online';
  if (status === 'connecting') return 'Connecting';
  return 'Offline';
}

function statusTone(status: HybriePeer['status']): string {
  if (status === 'online') return colors.success;
  if (status === 'connecting') return colors.warning;
  return colors.mutedForeground;
}

export function NativeAdaptiveComputeOverlay({ visible = true }: { visible?: boolean }) {
  const insets = useSafeAreaInsets();
  const [open, setOpen] = useState(false);
  const { data, isLoading, isFetching, error } = useQuery({
    queryKey: ['hybrie', 'peers', 'native'],
    queryFn: fetchHybriePeers,
    enabled: visible,
    staleTime: 5_000,
    retry: 1,
    refetchInterval: visible ? REFRESH_INTERVAL_MS : false,
  });

  const peers = data?.peers || [];
  const onlineDesktopPeer = useMemo(
    () => peers.find((peer) => peer.role === 'desktop' && peer.status === 'online') || null,
    [peers]
  );
  const summaryText = useMemo(() => {
    if (onlineDesktopPeer) return 'Desktop peer connected. Adaptive compute active.';
    if (error) return 'Unable to load adaptive compute status.';
    if (isLoading || isFetching) return 'Checking peer availability...';
    return 'No desktop peer connected.';
  }, [error, isFetching, isLoading, onlineDesktopPeer]);
  const dotColor = onlineDesktopPeer ? colors.success : colors.warning;

  if (!visible) return null;

  return (
    <>
      <View pointerEvents="box-none" style={StyleSheet.absoluteFill}>
        <View style={[styles.anchor, { top: insets.top + 12 }]}>
          <TouchableOpacity style={styles.trigger} activeOpacity={0.92} onPress={() => setOpen(true)}>
            <View style={[styles.triggerDot, { backgroundColor: dotColor }]} />
            <Text style={styles.triggerText}>Adaptive Compute</Text>
            {isLoading || isFetching ? (
              <ActivityIndicator size="small" color={colors.mutedForeground} />
            ) : (
              <Icon name="chevron-right" size={14} color={colors.mutedForeground} />
            )}
          </TouchableOpacity>
        </View>
      </View>

      <Modal visible={open} transparent animationType="fade" onRequestClose={() => setOpen(false)}>
        <Pressable style={styles.backdrop} onPress={() => setOpen(false)}>
          <View style={[styles.sheetWrap, { paddingTop: insets.top + 56, paddingBottom: insets.bottom + 20 }]}>
            <Pressable style={styles.sheet} onPress={(event: GestureResponderEvent) => event.stopPropagation()}>
              <View style={styles.sheetHeader}>
                <View style={styles.sheetHeaderText}>
                  <Text style={styles.sheetTitle}>Adaptive Compute</Text>
                  <Text style={styles.sheetSubtitle}>{summaryText}</Text>
                </View>
                <TouchableOpacity style={styles.closeButton} onPress={() => setOpen(false)}>
                  <Icon name="x" size={16} color={colors.foreground} />
                </TouchableOpacity>
              </View>

              <View style={styles.summaryCard}>
                <View style={styles.summaryRow}>
                  <Text style={styles.summaryLabel}>Peer mesh</Text>
                  <Text style={styles.summaryValue}>
                    {data ? (data.p2p_enabled === false ? 'Unavailable' : 'Available') : 'Checking'}
                  </Text>
                </View>
                <View style={styles.summaryRow}>
                  <Text style={styles.summaryLabel}>Desktop peers</Text>
                  <Text style={styles.summaryValue}>
                    {peers.filter((peer) => peer.role === 'desktop' && peer.status === 'online').length}
                  </Text>
                </View>
                <View style={styles.summaryRow}>
                  <Text style={styles.summaryLabel}>Adapters ready</Text>
                  <Text style={styles.summaryValue}>
                    {peers.reduce((total, peer) => total + (peer.adapterCount || 0), 0)}
                  </Text>
                </View>
              </View>

              <Text style={styles.helpText}>
                Native iOS observes compute availability here. Start or reconnect the desktop app to enable adaptive compute for this account.
              </Text>

              <ScrollView contentContainerStyle={styles.peerList}>
                {peers.length === 0 ? (
                  <View style={styles.emptyCard}>
                    <Text style={styles.emptyTitle}>No peers yet</Text>
                    <Text style={styles.emptyBody}>Open the desktop console and enable Adaptive Compute to see live peer status here.</Text>
                  </View>
                ) : (
                  peers.map((peer) => (
                    <View key={peer.peerId} style={styles.peerCard}>
                      <View style={styles.peerTopRow}>
                        <View style={styles.peerTitleWrap}>
                          <View style={[styles.peerDot, { backgroundColor: statusTone(peer.status) }]} />
                          <Text style={styles.peerTitle} numberOfLines={1}>
                            {peer.hostname || peer.peerId}
                          </Text>
                        </View>
                        <Text style={[styles.peerStatus, { color: statusTone(peer.status) }]}>
                          {peerStatusLabel(peer.status)}
                        </Text>
                      </View>
                      <Text style={styles.peerMeta}>
                        {peerRoleLabel(peer.role)} · {peer.adapterCount} adapter{peer.adapterCount === 1 ? '' : 's'}
                        {typeof peer.latencyMs === 'number' ? ` · ${Math.round(peer.latencyMs)}ms` : ''}
                      </Text>
                    </View>
                  ))
                )}
              </ScrollView>
            </Pressable>
          </View>
        </Pressable>
      </Modal>
    </>
  );
}

const styles = StyleSheet.create({
  anchor: {
    position: 'absolute',
    left: 0,
    right: 0,
    alignItems: 'center',
    zIndex: 80,
  },
  trigger: {
    minHeight: 34,
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: 'rgba(255,255,255,0.94)',
    paddingHorizontal: spacing.md,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    shadowColor: '#000',
    shadowOpacity: 0.08,
    shadowRadius: 12,
    shadowOffset: { width: 0, height: 4 },
    elevation: 4,
  },
  triggerDot: {
    width: 8,
    height: 8,
    borderRadius: 999,
  },
  triggerText: {
    ...typography.caption,
    color: colors.foreground,
    fontWeight: '700',
  },
  backdrop: {
    flex: 1,
    backgroundColor: colors.overlay,
  },
  sheetWrap: {
    flex: 1,
    justifyContent: 'flex-start',
    paddingHorizontal: spacing.md,
  },
  sheet: {
    borderRadius: radii.xl,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    padding: spacing.lg,
    gap: spacing.md,
    shadowColor: '#000',
    shadowOpacity: 0.12,
    shadowRadius: 20,
    shadowOffset: { width: 0, height: 8 },
    elevation: 10,
  },
  sheetHeader: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: spacing.md,
  },
  sheetHeaderText: {
    flex: 1,
  },
  sheetTitle: {
    ...typography.bodyStrong,
    color: colors.foreground,
    fontSize: 17,
    lineHeight: 22,
    fontWeight: '700',
  },
  sheetSubtitle: {
    ...typography.body,
    color: colors.mutedForeground,
    marginTop: spacing.xs,
  },
  closeButton: {
    width: 36,
    height: 36,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: colors.secondary,
  },
  summaryCard: {
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.secondary,
    padding: spacing.md,
    gap: spacing.sm,
  },
  summaryRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.md,
  },
  summaryLabel: {
    ...typography.body,
    color: colors.mutedForeground,
    fontWeight: '600',
  },
  summaryValue: {
    ...typography.bodyStrong,
    color: colors.foreground,
    fontWeight: '700',
  },
  helpText: {
    ...typography.body,
    color: colors.mutedForeground,
  },
  peerList: {
    gap: spacing.sm,
  },
  emptyCard: {
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.cardMuted,
    padding: spacing.lg,
    gap: spacing.xs,
  },
  emptyTitle: {
    ...typography.bodyStrong,
    color: colors.foreground,
    fontWeight: '700',
  },
  emptyBody: {
    ...typography.body,
    color: colors.mutedForeground,
  },
  peerCard: {
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.card,
    padding: spacing.md,
    gap: spacing.xs,
  },
  peerTopRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.md,
  },
  peerTitleWrap: {
    flex: 1,
    minWidth: 0,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
  },
  peerDot: {
    width: 8,
    height: 8,
    borderRadius: 999,
  },
  peerTitle: {
    ...typography.bodyStrong,
    color: colors.foreground,
    fontWeight: '700',
  },
  peerStatus: {
    ...typography.caption,
    fontWeight: '700',
  },
  peerMeta: {
    ...typography.caption,
    color: colors.mutedForeground,
  },
});

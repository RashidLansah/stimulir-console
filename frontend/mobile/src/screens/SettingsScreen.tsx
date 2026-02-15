import React from 'react';
import { SafeAreaView, StyleSheet, Text, TouchableOpacity, View } from 'react-native';

import { useAuth } from '../state/auth';

export function SettingsScreen() {
  const { user, isOverlord, signOut, refreshUser } = useAuth();

  return (
    <SafeAreaView style={styles.safe}>
      <View style={styles.header}>
        <Text style={styles.title}>Settings</Text>
        <Text style={styles.subtitle}>Account and device</Text>
      </View>

      <View style={styles.card}>
        <View style={styles.row}>
          <Text style={styles.label}>Signed in as</Text>
          <Text style={styles.value}>{user?.email || '—'}</Text>
        </View>
        <View style={styles.row}>
          <Text style={styles.label}>Role</Text>
          <Text style={styles.value}>{isOverlord ? 'Overlord' : 'Operator'}</Text>
        </View>

        <View style={styles.divider} />

        <TouchableOpacity style={styles.secondaryButton} onPress={refreshUser}>
          <Text style={styles.secondaryButtonText}>Refresh profile</Text>
        </TouchableOpacity>

        <TouchableOpacity style={[styles.secondaryButton, styles.destructive]} onPress={signOut}>
          <Text style={[styles.secondaryButtonText, styles.destructiveText]}>Sign out</Text>
        </TouchableOpacity>
      </View>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: '#0f172a' },
  header: { paddingHorizontal: 16, paddingTop: 8, paddingBottom: 10 },
  title: { color: '#f8fafc', fontSize: 26, fontWeight: '900', letterSpacing: -0.5 },
  subtitle: { color: '#94a3b8', marginTop: 4 },
  card: {
    margin: 16,
    backgroundColor: '#111827',
    borderRadius: 18,
    padding: 14,
    borderWidth: 1,
    borderColor: 'rgba(51, 65, 85, 0.9)',
    gap: 10,
  },
  row: { flexDirection: 'row', justifyContent: 'space-between', gap: 10 },
  label: { color: '#94a3b8', fontSize: 12, fontWeight: '800', textTransform: 'uppercase', letterSpacing: 0.6 },
  value: { color: '#e2e8f0', fontSize: 13, fontWeight: '700', flexShrink: 1, textAlign: 'right' },
  divider: { height: 1, backgroundColor: 'rgba(51,65,85,0.6)', marginVertical: 8 },
  secondaryButton: {
    borderColor: '#475569',
    borderWidth: 1,
    borderRadius: 14,
    paddingVertical: 12,
    alignItems: 'center',
  },
  secondaryButtonText: { color: '#e2e8f0', fontWeight: '800' },
  destructive: { borderColor: 'rgba(248, 113, 113, 0.5)' },
  destructiveText: { color: '#f87171' },
});

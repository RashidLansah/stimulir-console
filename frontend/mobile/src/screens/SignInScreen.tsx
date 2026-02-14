import React, { useMemo, useState } from 'react';
import {
  ActivityIndicator,
  KeyboardAvoidingView,
  Platform,
  SafeAreaView,
  StyleSheet,
  Text,
  TextInput,
  TouchableOpacity,
  View,
} from 'react-native';

import { useAuth } from '../state/auth';
import { SUPABASE_URL, SUPABASE_ANON_KEY } from '../lib/config';

export function SignInScreen() {
  const { signIn } = useAuth();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const canSubmit = useMemo(() => Boolean(email.trim()) && Boolean(password), [email, password]);
  const missingConfig = !SUPABASE_URL || !SUPABASE_ANON_KEY;

  return (
    <SafeAreaView style={styles.safe}>
      <KeyboardAvoidingView
        style={styles.container}
        behavior={Platform.OS === 'ios' ? 'padding' : undefined}
      >
        <View style={styles.header}>
          <Text style={styles.kicker}>STIMULIR</Text>
          <Text style={styles.title}>Console</Text>
          <Text style={styles.subtitle}>Sign in to continue</Text>
        </View>

        <View style={styles.card}>
          {missingConfig ? (
            <Text style={styles.configWarning}>
              Missing Supabase config. Set `EXPO_PUBLIC_SUPABASE_URL` and `EXPO_PUBLIC_SUPABASE_ANON_KEY` for builds.
            </Text>
          ) : null}

          <Text style={styles.label}>Email</Text>
          <TextInput
            autoCapitalize="none"
            keyboardType="email-address"
            placeholder="you@company.com"
            placeholderTextColor="#64748b"
            style={styles.input}
            value={email}
            onChangeText={setEmail}
          />

          <Text style={[styles.label, { marginTop: 12 }]}>Password</Text>
          <TextInput
            secureTextEntry
            placeholder="Password"
            placeholderTextColor="#64748b"
            style={styles.input}
            value={password}
            onChangeText={setPassword}
          />

          <TouchableOpacity
            accessibilityRole="button"
            style={[styles.button, !canSubmit && styles.buttonDisabled]}
            disabled={missingConfig || !canSubmit || loading}
            onPress={async () => {
              setLoading(true);
              setError(null);
              try {
                await signIn(email.trim(), password);
              } catch (err: any) {
                setError(err?.message || 'Login failed');
              } finally {
                setLoading(false);
              }
            }}
          >
            {loading ? (
              <ActivityIndicator color="#0f172a" />
            ) : (
              <Text style={styles.buttonText}>Sign In</Text>
            )}
          </TouchableOpacity>

          {error ? <Text style={styles.error}>{error}</Text> : null}
        </View>

        <View style={styles.footer}>
          <Text style={styles.footerText}>
            By signing in, you agree to use company credentials only.
          </Text>
        </View>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: '#0f172a' },
  container: { flex: 1, paddingHorizontal: 16, paddingTop: 18, gap: 18 },
  header: { paddingTop: 10 },
  kicker: { color: '#FFC800', fontWeight: '800', letterSpacing: 2, fontSize: 12 },
  title: { color: '#f8fafc', fontWeight: '900', fontSize: 34, letterSpacing: -0.8 },
  subtitle: { color: '#cbd5e1', marginTop: 6 },
  card: {
    backgroundColor: '#111827',
    borderRadius: 18,
    padding: 16,
    borderColor: '#334155',
    borderWidth: 1,
  },
  configWarning: {
    color: '#fbbf24',
    fontWeight: '700',
    lineHeight: 18,
    marginBottom: 12,
  },
  label: { color: '#e2e8f0', fontSize: 12, fontWeight: '700', letterSpacing: 0.6, textTransform: 'uppercase' },
  input: {
    marginTop: 8,
    borderWidth: 1,
    borderColor: '#334155',
    borderRadius: 12,
    color: '#f8fafc',
    paddingHorizontal: 12,
    paddingVertical: 11,
    backgroundColor: 'rgba(15, 23, 42, 0.6)',
  },
  button: {
    marginTop: 16,
    backgroundColor: '#FFC800',
    borderRadius: 14,
    alignItems: 'center',
    justifyContent: 'center',
    paddingVertical: 13,
  },
  buttonDisabled: {
    opacity: 0.55,
  },
  buttonText: { color: '#0f172a', fontWeight: '900', fontSize: 14, letterSpacing: 0.4 },
  error: { color: '#fda4af', marginTop: 12, fontWeight: '600' },
  footer: { marginTop: 'auto', paddingBottom: 18 },
  footerText: { color: '#94a3b8', fontSize: 12, lineHeight: 16 },
});

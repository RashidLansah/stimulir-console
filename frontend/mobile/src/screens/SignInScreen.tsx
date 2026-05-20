import React, { useMemo, useState } from 'react';
import {
  ActivityIndicator,
  Image,
  KeyboardAvoidingView,
  Linking,
  Platform,
  SafeAreaView,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  TouchableOpacity,
  View,
} from 'react-native';
import Svg, { Path } from 'react-native-svg';

import { useAuth } from '../state/auth';
import { SUPABASE_URL, SUPABASE_ANON_KEY } from '../lib/config';
import { openMagicLinkInboxHint, sendMagicLink, signInWithGoogleNative } from '../lib/auth/native-oauth';
import { authColors, radii } from '../lib/theme';
import {
  LEGAL_PRIVACY_URL,
  LEGAL_TERMS_URL,
  createSignupLegalConsentMetadata,
} from '../lib/legal';

const SIGNUP_CONSENT_ERROR = 'Please accept the Terms of Service and acknowledge the Privacy Policy to create an account.';

export function SignInScreen() {
  const { signIn, signUp } = useAuth();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [magicSent, setMagicSent] = useState(false);
  const [mode, setMode] = useState<'password' | 'magic'>('password');

  const [isSignUp, setIsSignUp] = useState(false);
  const [signupBusinessName, setSignupBusinessName] = useState('');
  const [signupIndustry, setSignupIndustry] = useState('');
  const [signupJobRole, setSignupJobRole] = useState('');
  const [acceptedLegal, setAcceptedLegal] = useState(false);
  const [signupSuccess, setSignupSuccess] = useState<string | null>(null);

  const canSubmit = useMemo(() => {
    const e = email.trim();
    if (!e) return false;
    if (mode === 'magic') return true;
    if (!password) return false;
    if (!isSignUp) return true;
    return Boolean(signupBusinessName.trim()) && Boolean(signupIndustry.trim()) && Boolean(signupJobRole.trim()) && acceptedLegal;
  }, [acceptedLegal, email, isSignUp, mode, password, signupBusinessName, signupIndustry, signupJobRole]);
  const missingConfig = !SUPABASE_URL || !SUPABASE_ANON_KEY;

  return (
    <SafeAreaView style={styles.safe}>
      <KeyboardAvoidingView
        style={styles.container}
        behavior={Platform.OS === 'ios' ? 'padding' : undefined}
      >
        <ScrollView
          contentContainerStyle={styles.scrollContent}
          keyboardShouldPersistTaps="handled"
          showsVerticalScrollIndicator={false}
        >
          <View style={styles.card}>
            <View style={styles.header}>
              <Image source={require('../../assets/web-auth-logo.png')} style={styles.logo} resizeMode="contain" />
              <Text style={styles.title}>Stimulir Console</Text>
              <Text style={styles.subtitle}>Sign in to your workspace</Text>
            </View>

            {signupSuccess ? (
              <View style={styles.successBox}>
                <Text style={styles.successTitle}>Check your email</Text>
                <Text style={styles.successBody}>{signupSuccess}</Text>
              </View>
            ) : null}

            {missingConfig ? (
              <Text style={styles.configWarning}>
                Missing Supabase config. Set `EXPO_PUBLIC_SUPABASE_URL` and `EXPO_PUBLIC_SUPABASE_ANON_KEY`.
              </Text>
            ) : null}

            <TouchableOpacity
              accessibilityRole="button"
              style={styles.oauthButton}
              disabled={missingConfig || loading}
              onPress={async () => {
                setLoading(true);
                setError(null);
                setMagicSent(false);
                setSignupSuccess(null);
                try {
                  if (isSignUp && !acceptedLegal) {
                    setError(SIGNUP_CONSENT_ERROR);
                    return;
                  }
                  await signInWithGoogleNative();
                } catch (err: any) {
                  const msg = String(err?.message || 'Google sign-in failed');
                  if (msg.toLowerCase().includes('invalid api key')) {
                    setError('Invalid Supabase key. Check EXPO_PUBLIC_SUPABASE_URL and EXPO_PUBLIC_SUPABASE_ANON_KEY.');
                  } else {
                    setError(msg);
                  }
                } finally {
                  setLoading(false);
                }
              }}
            >
              {loading ? (
                <ActivityIndicator color={authColors.text} />
              ) : (
                <View style={styles.oauthRow}>
                  <Svg width={20} height={20} viewBox="0 0 24 24">
                    <Path
                      fill="#4285F4"
                      d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z"
                    />
                    <Path
                      fill="#34A853"
                      d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z"
                    />
                    <Path
                      fill="#FBBC05"
                      d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.07H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.93l2.85-2.84z"
                    />
                    <Path
                      fill="#EA4335"
                      d="M12 4.75c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 1.09 14.97 0 12 0 7.7 0 3.99 2.47 2.18 7.07l3.66 2.84c.87-2.6 3.3-4.53 6.16-4.53z"
                    />
                  </Svg>
                  <Text style={styles.oauthButtonText}>Continue with Google</Text>
                </View>
              )}
            </TouchableOpacity>

            <View style={styles.dividerRow}>
              <View style={styles.dividerLine} />
              <Text style={styles.dividerText}>OR CONTINUE WITH EMAIL</Text>
              <View style={styles.dividerLine} />
            </View>

            <Text style={styles.label}>Email</Text>
            <TextInput
              autoCapitalize="none"
              keyboardType="email-address"
              placeholder="name@company.com"
              placeholderTextColor={authColors.muted}
              style={styles.input}
              value={email}
              onChangeText={(v) => {
                setEmail(v);
                if (signupSuccess) setSignupSuccess(null);
              }}
            />

            {mode === 'password' ? (
              <>
                <Text style={[styles.label, { marginTop: 12 }]}>Password</Text>
                <TextInput
                  secureTextEntry
                  placeholder="••••••••"
                  placeholderTextColor={authColors.muted}
                  style={styles.input}
                  value={password}
                  onChangeText={setPassword}
                />

                {isSignUp ? (
                  <>
                    <Text style={[styles.label, { marginTop: 12 }]}>Business Name</Text>
                    <TextInput
                      placeholder="Acme, Inc."
                      placeholderTextColor={authColors.muted}
                      style={styles.input}
                      value={signupBusinessName}
                      onChangeText={setSignupBusinessName}
                    />

                    <Text style={[styles.label, { marginTop: 12 }]}>Industry</Text>
                    <TextInput
                      placeholder="SaaS, Retail, Healthcare"
                      placeholderTextColor={authColors.muted}
                      style={styles.input}
                      value={signupIndustry}
                      onChangeText={setSignupIndustry}
                    />

                    <Text style={[styles.label, { marginTop: 12 }]}>Role</Text>
                    <TextInput
                      placeholder="Founder / Finance Manager"
                      placeholderTextColor={authColors.muted}
                      style={styles.input}
                      value={signupJobRole}
                      onChangeText={setSignupJobRole}
                    />

                    <TouchableOpacity
                      accessibilityRole="checkbox"
                      accessibilityState={{ checked: acceptedLegal }}
                      style={styles.consentRow}
                      onPress={() => setAcceptedLegal((value) => !value)}
                    >
                      <View style={[styles.checkbox, acceptedLegal && styles.checkboxChecked]}>
                        {acceptedLegal ? <Text style={styles.checkboxMark}>✓</Text> : null}
                      </View>
                      <Text style={styles.consentText}>
                        I agree to the{' '}
                        <Text style={styles.legalLink} onPress={() => Linking.openURL(LEGAL_TERMS_URL)}>
                          Terms of Service
                        </Text>{' '}
                        and acknowledge the{' '}
                        <Text style={styles.legalLink} onPress={() => Linking.openURL(LEGAL_PRIVACY_URL)}>
                          Privacy Policy
                        </Text>
                        .
                      </Text>
                    </TouchableOpacity>
                  </>
                ) : null}
              </>
            ) : null}

            <TouchableOpacity
              accessibilityRole="button"
              style={[styles.button, (loading || !canSubmit) && styles.buttonDisabled]}
              disabled={missingConfig || loading || !canSubmit}
              onPress={async () => {
                setLoading(true);
                setError(null);
                setMagicSent(false);
                setSignupSuccess(null);
                try {
                  if (mode === 'magic') {
                    if (!email.trim()) {
                      setError('Email is required');
                      return;
                    }
                    await sendMagicLink(email.trim());
                    setMagicSent(true);
                    await openMagicLinkInboxHint();
                  } else {
                    if (!email.trim()) {
                      setError('Email is required');
                      return;
                    }
                    if (!password) {
                      setError('Password is required');
                      return;
                    }
                    if (isSignUp) {
                      if (!acceptedLegal) {
                        setError(SIGNUP_CONSENT_ERROR);
                        return;
                      }
                      if (!signupBusinessName.trim() || !signupIndustry.trim() || !signupJobRole.trim()) {
                        setError('Please fill in all fields');
                        return;
                      }
                      await signUp({
                        email: email.trim(),
                        password,
                        signupBusinessName,
                        signupIndustry,
                        signupJobRole,
                        signupLegalConsent: createSignupLegalConsentMetadata(),
                      });
                      setSignupSuccess('We sent a verification link. After you verify, come back and sign in.');
                    } else {
                      await signIn(email.trim(), password);
                    }
                  }
                } catch (err: any) {
                  setError(err?.message || (mode === 'magic' ? 'Failed to send magic link' : 'Login failed'));
                } finally {
                  setLoading(false);
                }
              }}
            >
              {loading ? (
                <ActivityIndicator color={authColors.primaryText} />
              ) : (
                <Text style={styles.buttonText}>
                  {mode === 'magic' ? 'Send Magic Link' : isSignUp ? 'Create Account' : 'Sign In'}
                </Text>
              )}
            </TouchableOpacity>

            {error ? <Text style={styles.error}>{error}</Text> : null}
            {magicSent ? (
              <Text style={styles.magicSent}>
                Magic link sent. Check your email and tap the link to return to the app.
              </Text>
            ) : null}

            <View style={styles.links}>
              <TouchableOpacity
                accessibilityRole="button"
                disabled={loading}
                onPress={() => {
                  if (isSignUp) return;
                  setMode((m) => (m === 'magic' ? 'password' : 'magic'));
                  setError(null);
                  setMagicSent(false);
                  setSignupSuccess(null);
                }}
              >
                <Text style={styles.linkText}>Sign in with magic link instead</Text>
              </TouchableOpacity>

              <TouchableOpacity
                accessibilityRole="button"
                disabled={loading || mode === 'magic'}
                onPress={() => {
                  setIsSignUp((v) => !v);
                  setError(null);
                  setMagicSent(false);
                  setSignupSuccess(null);
                  setMode('password');
                  setPassword('');
                  setAcceptedLegal(false);
                }}
              >
                <Text style={styles.secondaryLinkText}>
                  {isSignUp ? 'Already have an account? Sign in' : "Don't have an account? Sign up"}
                </Text>
              </TouchableOpacity>
            </View>
          </View>

        </ScrollView>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: authColors.pageBg },
  container: { flex: 1 },
  scrollContent: { flexGrow: 1, paddingHorizontal: 16, paddingVertical: 18, justifyContent: 'center' },
  header: { alignItems: 'center', paddingBottom: 14 },
  logo: { width: 34, height: 34 },
  title: { color: authColors.text, fontWeight: '700', fontSize: 24, letterSpacing: -0.3, marginTop: 10 },
  subtitle: { color: authColors.muted, marginTop: 6, fontSize: 13, fontWeight: '500' },
  card: {
    width: '100%',
    maxWidth: 440,
    alignSelf: 'center',
    backgroundColor: authColors.card,
    borderRadius: 20,
    paddingVertical: 18,
    paddingHorizontal: 16,
    borderColor: authColors.border,
    borderWidth: 1,
    shadowColor: '#000000',
    shadowOpacity: 0.08,
    shadowRadius: 22,
    shadowOffset: { width: 0, height: 16 },
    elevation: 3,
  },
  successBox: {
    borderWidth: 1,
    borderColor: authColors.border,
    backgroundColor: authColors.inputBg,
    borderRadius: 14,
    padding: 12,
    marginBottom: 12,
  },
  successTitle: { color: authColors.text, fontWeight: '800', fontSize: 14 },
  successBody: { color: authColors.muted, fontWeight: '600', fontSize: 13, marginTop: 6, lineHeight: 18 },
  configWarning: {
    color: authColors.text,
    fontWeight: '800',
    lineHeight: 18,
    marginBottom: 12,
    padding: 10,
    borderRadius: radii.md,
    backgroundColor: authColors.inputBg,
    borderWidth: 1,
    borderColor: authColors.border,
  },
  label: {
    color: authColors.text,
    fontSize: 14,
    fontWeight: '600',
    marginTop: 2,
  },
  input: {
    marginTop: 8,
    borderWidth: 1,
    borderColor: authColors.border,
    borderRadius: 14,
    color: authColors.text,
    paddingHorizontal: 12,
    paddingVertical: 11,
    backgroundColor: authColors.inputBg,
  },
  consentRow: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: 10,
    marginTop: 14,
    padding: 12,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: authColors.border,
    backgroundColor: authColors.inputBg,
  },
  checkbox: {
    width: 18,
    height: 18,
    borderRadius: 5,
    borderWidth: 1,
    borderColor: authColors.border,
    alignItems: 'center',
    justifyContent: 'center',
    marginTop: 1,
  },
  checkboxChecked: {
    backgroundColor: authColors.primary,
    borderColor: authColors.primary,
  },
  checkboxMark: { color: authColors.primaryText, fontWeight: '900', fontSize: 12, lineHeight: 14 },
  consentText: { flex: 1, color: authColors.muted, fontWeight: '600', fontSize: 12, lineHeight: 18 },
  legalLink: { color: authColors.text, fontWeight: '800', textDecorationLine: 'underline' },
  button: {
    marginTop: 16,
    backgroundColor: authColors.primary,
    borderRadius: 12,
    alignItems: 'center',
    justifyContent: 'center',
    paddingVertical: 13,
    shadowColor: '#000000',
    shadowOpacity: 0.14,
    shadowRadius: 14,
    shadowOffset: { width: 0, height: 10 },
    elevation: 2,
  },
  oauthButton: {
    backgroundColor: authColors.card,
    borderRadius: 12,
    alignItems: 'center',
    justifyContent: 'center',
    paddingVertical: 13,
    borderWidth: 1,
    borderColor: authColors.border,
    marginBottom: 10,
  },
  oauthRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 10 },
  oauthButtonText: { color: authColors.text, fontWeight: '600', fontSize: 14 },
  dividerRow: { flexDirection: 'row', alignItems: 'center', gap: 10, marginVertical: 12 },
  dividerLine: { flex: 1, height: 1, backgroundColor: authColors.border },
  dividerText: { color: authColors.muted, fontSize: 10, fontWeight: '900', letterSpacing: 0.8 },
  buttonDisabled: {
    opacity: 0.7,
  },
  buttonText: { color: authColors.primaryText, fontWeight: '700', fontSize: 14, letterSpacing: 0.2 },
  error: {
    color: authColors.danger,
    marginTop: 12,
    fontWeight: '700',
    backgroundColor: authColors.dangerSoft,
    borderWidth: 1,
    borderColor: 'rgba(220, 38, 38, 0.18)',
    padding: 10,
    borderRadius: radii.md,
  },
  magicSent: { color: authColors.muted, marginTop: 10, lineHeight: 18, fontWeight: '600' },
  links: { marginTop: 14, gap: 10, alignItems: 'flex-start' },
  linkText: { color: authColors.text, fontWeight: '600', fontSize: 13 },
  secondaryLinkText: { color: authColors.muted, fontWeight: '600', fontSize: 13 },
});

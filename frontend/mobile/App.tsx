import 'react-native-gesture-handler';

import React from 'react';
import { NavigationContainer, useNavigationContainerRef } from '@react-navigation/native';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import { enableScreens } from 'react-native-screens';
import { Linking } from 'react-native';
import AsyncStorage from '@react-native-async-storage/async-storage';
import { PersistQueryClientProvider } from '@tanstack/react-query-persist-client';

import { AuthProvider, useAuth } from './src/state/auth';
import { ProfileProvider } from './src/state/profile';
import { RootNavigator } from './src/navigation/RootNavigator';
import { usePushDeepLinks } from './src/hooks/usePushDeepLinks';
import { OpsDomainProvider, useOpsDomain } from './src/state/ops-domain';
import { MonthScopeProvider } from './src/state/month-scope';
import type { RootStackParamList } from './src/navigation/types';
import { useNativeDeepLinks } from './src/hooks/useNativeDeepLinks';
import { queryClient, queryPersister } from './src/lib/query/client';

enableScreens();
const NAVIGATION_STATE_STORAGE_KEY = 'stimulir:native_navigation_state:v1';

export default function App() {
  usePushDeepLinks();

  return (
    <SafeAreaProvider>
      <PersistQueryClientProvider
        client={queryClient}
        persistOptions={{
          persister: queryPersister,
          maxAge: 12 * 60 * 60 * 1000,
        }}
      >
        <AuthProvider>
          <ProfileProvider>
            <OpsDomainProvider>
              <MonthScopeProvider>
                <NavigationRoot />
              </MonthScopeProvider>
            </OpsDomainProvider>
          </ProfileProvider>
        </AuthProvider>
      </PersistQueryClientProvider>
    </SafeAreaProvider>
  );
}

function NavigationRoot() {
  const { ready, isAuthenticated } = useAuth();
  const { setOpsDomain } = useOpsDomain();
  const navigationRef = useNavigationContainerRef<RootStackParamList>();
  const [navReady, setNavReady] = React.useState(false);
  const [navStateReady, setNavStateReady] = React.useState(false);
  const [initialNavState, setInitialNavState] = React.useState<any>(undefined);

  useNativeDeepLinks({
    navigationRef,
    isAuthenticated,
    navReady,
    setOpsDomain,
  });

  React.useEffect(() => {
    let mounted = true;
    (async () => {
      try {
        const initialUrl = await Linking.getInitialURL();
        if (initialUrl) {
          return;
        }
        const rawState = await AsyncStorage.getItem(NAVIGATION_STATE_STORAGE_KEY);
        if (!mounted || !rawState) return;
        setInitialNavState(JSON.parse(rawState) as unknown);
      } catch {
        // ignore
      } finally {
        if (mounted) setNavStateReady(true);
      }
    })();
    return () => {
      mounted = false;
    };
  }, []);

  React.useEffect(() => {
    if (!ready || isAuthenticated) return;
    AsyncStorage.removeItem(NAVIGATION_STATE_STORAGE_KEY).catch(() => undefined);
  }, [isAuthenticated, ready]);

  if (!navStateReady) {
    return null;
  }

  return (
    <NavigationContainer
      initialState={initialNavState}
      ref={navigationRef}
      onReady={() => {
        setNavReady(true);
      }}
      onStateChange={(state) => {
        if (!state || !ready || !isAuthenticated) return;
        AsyncStorage.setItem(NAVIGATION_STATE_STORAGE_KEY, JSON.stringify(state)).catch(() => undefined);
      }}
    >
      <RootNavigator />
    </NavigationContainer>
  );
}

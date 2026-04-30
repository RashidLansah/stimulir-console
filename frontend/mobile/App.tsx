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
import { OpsWorkspaceProvider, useOpsWorkspace } from './src/state/ops-domain';
import { MonthScopeProvider } from './src/state/month-scope';
import type { RootStackParamList } from './src/navigation/types';
import { useNativeDeepLinks } from './src/hooks/useNativeDeepLinks';
import { queryClient, queryPersister } from './src/lib/query/client';
import { NativeAdaptiveComputeOverlay } from './src/components/mobile/NativeAdaptiveComputeOverlay';

enableScreens();
const NAVIGATION_STATE_STORAGE_KEY = 'stimulir:native_navigation_state:v1';

function getDeepestRouteName(state: any): string | undefined {
  const index = Number(state?.index ?? 0);
  const route = state?.routes?.[index];
  if (!route) return undefined;
  if (route.state) return getDeepestRouteName(route.state);
  return route.name as string;
}

function shouldDiscardStoredNavigationState(state: any): boolean {
  // Mobile home is a fresh inbox chat. Do not restore the legacy native Home tab as startup state.
  return getDeepestRouteName(state) === 'Home';
}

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
            <OpsWorkspaceProvider>
              <MonthScopeProvider>
                <NavigationRoot />
              </MonthScopeProvider>
            </OpsWorkspaceProvider>
          </ProfileProvider>
        </AuthProvider>
      </PersistQueryClientProvider>
    </SafeAreaProvider>
  );
}

function NavigationRoot() {
  const { ready, isAuthenticated } = useAuth();
  const { setOpsWorkspace } = useOpsWorkspace();
  const navigationRef = useNavigationContainerRef<RootStackParamList>();
  const [navReady, setNavReady] = React.useState(false);
  const [navStateReady, setNavStateReady] = React.useState(false);
  const [initialNavState, setInitialNavState] = React.useState<any>(undefined);
  const [currentRouteName, setCurrentRouteName] = React.useState<string | undefined>(undefined);

  useNativeDeepLinks({
    navigationRef,
    isAuthenticated,
    navReady,
    setOpsWorkspace,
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
        const parsedState = JSON.parse(rawState) as unknown;
        if (shouldDiscardStoredNavigationState(parsedState)) {
          await AsyncStorage.removeItem(NAVIGATION_STATE_STORAGE_KEY);
          return;
        }
        setInitialNavState(parsedState);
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
        setCurrentRouteName(navigationRef.getCurrentRoute()?.name);
      }}
      onStateChange={(state: any) => {
        setCurrentRouteName(getDeepestRouteName(state));
        if (!state || !ready || !isAuthenticated) return;
        AsyncStorage.setItem(NAVIGATION_STATE_STORAGE_KEY, JSON.stringify(state)).catch(() => undefined);
      }}
    >
      <RootNavigator />
      <NativeAdaptiveComputeOverlay
        visible={
          ready &&
          isAuthenticated &&
          currentRouteName !== 'ManagedAuth' &&
          currentRouteName !== 'WebApp' &&
          currentRouteName !== 'SignIn'
        }
      />
    </NavigationContainer>
  );
}

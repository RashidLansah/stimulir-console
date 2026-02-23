import 'react-native-gesture-handler';

import React from 'react';
import { NavigationContainer, useNavigationContainerRef } from '@react-navigation/native';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import { enableScreens } from 'react-native-screens';

import { AuthProvider, useAuth } from './src/state/auth';
import { ProfileProvider } from './src/state/profile';
import { RootNavigator } from './src/navigation/RootNavigator';
import { usePushDeepLinks } from './src/hooks/usePushDeepLinks';
import { OpsDomainProvider, useOpsDomain } from './src/state/ops-domain';
import { MonthScopeProvider } from './src/state/month-scope';
import type { RootStackParamList } from './src/navigation/types';
import { useNativeDeepLinks } from './src/hooks/useNativeDeepLinks';

enableScreens();

export default function App() {
  usePushDeepLinks();

  return (
    <SafeAreaProvider>
      <AuthProvider>
        <ProfileProvider>
          <OpsDomainProvider>
            <MonthScopeProvider>
              <NavigationRoot />
            </MonthScopeProvider>
          </OpsDomainProvider>
        </ProfileProvider>
      </AuthProvider>
    </SafeAreaProvider>
  );
}

function NavigationRoot() {
  const { isAuthenticated } = useAuth();
  const { setOpsDomain } = useOpsDomain();
  const navigationRef = useNavigationContainerRef<RootStackParamList>();
  const [navReady, setNavReady] = React.useState(false);

  useNativeDeepLinks({
    navigationRef,
    isAuthenticated,
    navReady,
    setOpsDomain,
  });

  return (
    <NavigationContainer
      ref={navigationRef}
      onReady={() => {
        setNavReady(true);
      }}
    >
      <RootNavigator />
    </NavigationContainer>
  );
}

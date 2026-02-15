import 'react-native-gesture-handler';

import React from 'react';
import { NavigationContainer } from '@react-navigation/native';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import { enableScreens } from 'react-native-screens';

import { AuthProvider } from './src/state/auth';
import { ProfileProvider } from './src/state/profile';
import { RootNavigator } from './src/navigation/RootNavigator';
import { usePushDeepLinks } from './src/hooks/usePushDeepLinks';

enableScreens();

export default function App() {
  usePushDeepLinks();

  return (
    <SafeAreaProvider>
      <AuthProvider>
        <ProfileProvider>
          <NavigationContainer>
            <RootNavigator />
          </NavigationContainer>
        </ProfileProvider>
      </AuthProvider>
    </SafeAreaProvider>
  );
}

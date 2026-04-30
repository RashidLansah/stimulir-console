import React from 'react';
import { createNativeStackNavigator } from '@react-navigation/native-stack';

import { useAuth } from '../state/auth';
import type { RootStackParamList } from './types';
import { SignInScreen } from '../screens/SignInScreen';
import { MainTabs } from './MainTabs';
import { TaskDetailScreen } from '../screens/TaskDetailScreen';
import { LoadingScreen } from '../screens/LoadingScreen';
import { WebAppScreen } from '../screens/WebAppScreen';
import { ChatThreadScreen } from '../screens/ChatThreadScreen';
import { ManagedAuthScreen } from '../screens/ManagedAuthScreen';
import { useOpsWorkspace } from '../state/ops-domain';

const Stack = createNativeStackNavigator<RootStackParamList>();

export function RootNavigator() {
  const { ready, isAuthenticated } = useAuth();
  const { opsWorkspace } = useOpsWorkspace();

  if (!ready) {
    return <LoadingScreen />;
  }

  return (
    <Stack.Navigator initialRouteName={isAuthenticated ? 'ChatThreadNew' : 'SignIn'} screenOptions={{ headerShown: false }}>
      {!isAuthenticated ? (
        <Stack.Screen name="SignIn" component={SignInScreen} />
      ) : (
        <Stack.Screen name="Main" component={MainTabs} />
      )}

      <Stack.Screen
        name="TaskDetail"
        component={TaskDetailScreen}
        options={{ headerShown: false }}
      />
      <Stack.Screen name="ManagedAuth" component={ManagedAuthScreen} options={{ headerShown: false }} />
      <Stack.Screen
        name="ChatThreadNew"
        component={ChatThreadScreen}
        initialParams={{ opsWorkspace, opsDomain: opsWorkspace, source: 'inbox' }}
        options={{ headerShown: false }}
      />
      <Stack.Screen name="ChatThreadSession" component={ChatThreadScreen} options={{ headerShown: false }} />
      <Stack.Screen name="WebApp" component={WebAppScreen} />
    </Stack.Navigator>
  );
}

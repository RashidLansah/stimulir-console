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
import { ContextStudioScreen } from '../screens/ContextStudioScreen';

const Stack = createNativeStackNavigator<RootStackParamList>();

export function RootNavigator() {
  const { ready, isAuthenticated } = useAuth();

  if (!ready) {
    return <LoadingScreen />;
  }

  return (
    <Stack.Navigator screenOptions={{ headerShown: false }}>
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
      <Stack.Screen name="ContextStudio" component={ContextStudioScreen} options={{ headerShown: false }} />
      <Stack.Screen name="ChatThreadNew" component={ChatThreadScreen} options={{ headerShown: false }} />
      <Stack.Screen name="ChatThreadSession" component={ChatThreadScreen} options={{ headerShown: false }} />
      <Stack.Screen name="WebApp" component={WebAppScreen} />
    </Stack.Navigator>
  );
}

import React from 'react';
import { createNativeStackNavigator } from '@react-navigation/native-stack';

import { useAuth } from '../state/auth';
import type { RootStackParamList } from './types';
import { SignInScreen } from '../screens/SignInScreen';
import { MainTabs } from './MainTabs';
import { TaskDetailScreen } from '../screens/TaskDetailScreen';
import { LoadingScreen } from '../screens/LoadingScreen';
import { ContextStudioScreen } from '../screens/ContextStudioScreen';
import { WebAppScreen } from '../screens/WebAppScreen';

const Stack = createNativeStackNavigator<RootStackParamList>();

export function RootNavigator() {
  const { ready, isAuthenticated } = useAuth();

  if (!ready) {
    return <LoadingScreen />;
  }

  return (
    <Stack.Navigator screenOptions={{ headerShown: false }}>
      {/* Hybrid approach: render the responsive web UI inside a WebView. */}
      <Stack.Screen name="WebApp" component={WebAppScreen} />

      {/* Legacy native flows (kept as fallback while transitioning) */}
      {!isAuthenticated ? <Stack.Screen name="SignIn" component={SignInScreen} /> : null}
      <Stack.Screen name="Main" component={MainTabs} />
      <Stack.Screen
        name="TaskDetail"
        component={TaskDetailScreen}
        options={{ headerShown: true, title: 'Task' }}
      />
      <Stack.Screen
        name="ContextStudio"
        component={ContextStudioScreen}
        options={{ headerShown: true, title: 'Context Studio' }}
      />
    </Stack.Navigator>
  );
}

import React from 'react';
import { createBottomTabNavigator } from '@react-navigation/bottom-tabs';
import { Text } from 'react-native';

import type { MainTabParamList } from './types';
import { OpsScreen } from '../screens/OpsScreen';
import { NotificationsScreen } from '../screens/NotificationsScreen';
import { SettingsScreen } from '../screens/SettingsScreen';

const Tab = createBottomTabNavigator<MainTabParamList>();

export function MainTabs() {
  return (
    <Tab.Navigator
      screenOptions={{
        headerShown: true,
        tabBarActiveTintColor: '#0f172a',
        tabBarInactiveTintColor: '#64748b',
        tabBarStyle: {
          borderTopColor: 'rgba(15,23,42,0.10)',
          backgroundColor: 'rgba(255,255,255,0.95)',
        },
      }}
    >
      <Tab.Screen
        name="Tasks"
        component={OpsScreen}
        options={{
          title: 'Ops',
          tabBarLabel: ({ color }) => <Text style={{ color, fontSize: 12 }}>Ops</Text>,
        }}
      />
      <Tab.Screen
        name="Inbox"
        component={NotificationsScreen}
        options={{ tabBarLabel: ({ color }) => <Text style={{ color, fontSize: 12 }}>Inbox</Text> }}
      />
      <Tab.Screen
        name="Settings"
        component={SettingsScreen}
        options={{ tabBarLabel: ({ color }) => <Text style={{ color, fontSize: 12 }}>Settings</Text> }}
      />
    </Tab.Navigator>
  );
}

import React from 'react';
import { createBottomTabNavigator } from '@react-navigation/bottom-tabs';
import { Text } from 'react-native';

import type { MainTabParamList } from './types';
import { TasksScreen } from '../screens/TasksScreen';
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
        component={TasksScreen}
        options={{ tabBarLabel: ({ color }) => <Text style={{ color, fontSize: 12 }}>Tasks</Text> }}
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

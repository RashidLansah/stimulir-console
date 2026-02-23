import React from 'react';
import { createBottomTabNavigator, type BottomTabBarProps } from '@react-navigation/bottom-tabs';
import { createNativeStackNavigator } from '@react-navigation/native-stack';
import { CommonActions } from '@react-navigation/native';

import type { MainTabParamList, MoreStackParamList } from './types';
import { OpsScreen } from '../screens/OpsScreen';
import { InboxScreen } from '../screens/InboxScreen';
import { LiveScreen } from '../screens/LiveScreen';
import { MoreScreen } from '../screens/MoreScreen';
import { ManageProfilesScreen } from '../screens/ManageProfilesScreen';
import { MobileBottomTabs, type BottomTabKey } from '../components/mobile/MobileBottomTabs';

const Tab = createBottomTabNavigator<MainTabParamList>();
const MoreStack = createNativeStackNavigator<MoreStackParamList>();

function tabKeyForRoute(name: keyof MainTabParamList): BottomTabKey {
  if (name === 'Inbox') return 'inbox';
  if (name === 'Live') return 'live';
  if (name === 'More') return 'more';
  return 'home';
}

function routeForTabKey(key: BottomTabKey): keyof MainTabParamList {
  if (key === 'inbox') return 'Inbox';
  if (key === 'live') return 'Live';
  if (key === 'more') return 'More';
  return 'Home';
}

function AppTabBar({ state, navigation }: BottomTabBarProps) {
  const activeRoute = state.routeNames[state.index] as keyof MainTabParamList;
  return (
    <MobileBottomTabs
      active={tabKeyForRoute(activeRoute)}
      onNavigate={(next) => {
        if (next === 'more') {
          navigation.dispatch(CommonActions.navigate('More', { screen: 'MoreHome' }));
          return;
        }
        const target = routeForTabKey(next);
        navigation.navigate(target as never);
      }}
    />
  );
}

function MoreStackNavigator() {
  return (
    <MoreStack.Navigator screenOptions={{ headerShown: false }}>
      <MoreStack.Screen name="MoreHome" component={MoreScreen} />
      <MoreStack.Screen name="ManageProfiles" component={ManageProfilesScreen} />
    </MoreStack.Navigator>
  );
}

export function MainTabs() {
  return (
    <Tab.Navigator
      tabBar={(props) => <AppTabBar {...props} />}
      screenOptions={{
        headerShown: false,
      }}
    >
      <Tab.Screen name="Home" component={OpsScreen} />
      <Tab.Screen name="Inbox" component={InboxScreen} />
      <Tab.Screen name="Live" component={LiveScreen} />
      <Tab.Screen name="More" component={MoreStackNavigator} />
    </Tab.Navigator>
  );
}

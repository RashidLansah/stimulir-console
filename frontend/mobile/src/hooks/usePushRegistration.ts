import { useEffect, useState } from 'react';
import * as Device from 'expo-device';
import * as Notifications from 'expo-notifications';
import Constants from 'expo-constants';
import { registerNotificationEndpoint } from '../lib/api';
import { supabase } from '../lib/supabase';
import { readSelectedBusinessProfileId } from '../lib/profile-storage';

Notifications.setNotificationHandler({
  handleNotification: async () => ({
    shouldShowAlert: true,
    shouldShowBanner: true,
    shouldShowList: true,
    shouldPlaySound: false,
    shouldSetBadge: false,
  }),
});

export function usePushRegistration(enabled: boolean) {
  const [registered, setRegistered] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;

    async function register() {
      if (!enabled || !Device.isDevice) return;

      try {
        const { status: existingStatus } = await Notifications.getPermissionsAsync();
        let finalStatus = existingStatus;
        if (existingStatus !== 'granted') {
          const permission = await Notifications.requestPermissionsAsync();
          finalStatus = permission.status;
        }
        if (finalStatus !== 'granted') {
          setError('Push permission was not granted');
          return;
        }

        const tokenResult = await Notifications.getDevicePushTokenAsync();
        const token = tokenResult.data;
        const environment = (Constants.expoConfig?.extra?.eas?.projectId ? 'production' : 'sandbox') as 'sandbox' | 'production';
        const {
          data: { session },
        } = await supabase.auth.getSession();
        const selectedBusinessProfileId = await readSelectedBusinessProfileId(session?.user?.id || null);

        await registerNotificationEndpoint({
          token,
          platform: 'ios',
          environment,
          businessProfileId: selectedBusinessProfileId || undefined,
        });

        if (!cancelled) {
          setRegistered(true);
          setError(null);
        }
      } catch (err: any) {
        if (!cancelled) {
          setError(err?.message || 'Failed to register for push notifications');
        }
      }
    }

    register();
    return () => {
      cancelled = true;
    };
  }, [enabled]);

  return { registered, error };
}

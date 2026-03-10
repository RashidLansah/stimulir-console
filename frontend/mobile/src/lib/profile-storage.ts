import AsyncStorage from '@react-native-async-storage/async-storage';

const LEGACY_SELECTED_PROFILE_STORAGE_KEY = 'stimulir:selected_business_profile_id';

function scopedSelectedProfileStorageKey(userId: string): string {
  return `${LEGACY_SELECTED_PROFILE_STORAGE_KEY}:${userId}`;
}

function normalizeId(value: unknown): string | null {
  const normalized = String(value || '').trim();
  return normalized || null;
}

export async function readSelectedBusinessProfileId(userId: string | null | undefined): Promise<string | null> {
  const normalizedUserId = normalizeId(userId);
  if (!normalizedUserId) return null;
  try {
    return normalizeId(await AsyncStorage.getItem(scopedSelectedProfileStorageKey(normalizedUserId)));
  } catch {
    return null;
  }
}

export async function writeSelectedBusinessProfileId(
  userId: string | null | undefined,
  profileId: string | null | undefined
): Promise<void> {
  const normalizedUserId = normalizeId(userId);
  if (!normalizedUserId) return;
  const normalizedProfileId = normalizeId(profileId);
  try {
    if (normalizedProfileId) {
      await AsyncStorage.setItem(scopedSelectedProfileStorageKey(normalizedUserId), normalizedProfileId);
    } else {
      await AsyncStorage.removeItem(scopedSelectedProfileStorageKey(normalizedUserId));
    }
  } catch {
    // ignore
  }
}

export async function clearLegacySelectedBusinessProfileId(): Promise<void> {
  try {
    await AsyncStorage.removeItem(LEGACY_SELECTED_PROFILE_STORAGE_KEY);
  } catch {
    // ignore
  }
}


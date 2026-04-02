export interface BusinessProfileVisibilityInput {
  enabled?: boolean | null;
  isPreview?: boolean | null;
  superadminOnly?: boolean | null;
  isOverlord: boolean;
}

export interface BusinessProfileVisibilityState {
  enabled: boolean;
  isPreview: boolean;
  superadminOnly: boolean;
  accessible: boolean;
  visible: boolean;
  providerEnabled: boolean;
  providerAccessible: boolean;
}

export function resolveBusinessProfileVisibility(
  input: BusinessProfileVisibilityInput,
): BusinessProfileVisibilityState {
  const enabled = input.enabled ?? true;
  const isPreview = input.isPreview ?? false;
  const superadminOnly = input.superadminOnly ?? false;
  const visibleToRole = !superadminOnly || input.isOverlord;

  return {
    enabled,
    isPreview,
    superadminOnly,
    accessible: enabled && visibleToRole,
    visible: (enabled || isPreview) && visibleToRole,
    providerEnabled: enabled,
    providerAccessible: enabled && visibleToRole,
  };
}

export type BusinessProfileIntegrationVisibilityInput = BusinessProfileVisibilityInput;
export type BusinessProfileIntegrationVisibilityState = BusinessProfileVisibilityState;

export function resolveBusinessProfileIntegrationVisibility(
  input: BusinessProfileIntegrationVisibilityInput,
): BusinessProfileIntegrationVisibilityState {
  return resolveBusinessProfileVisibility(input);
}

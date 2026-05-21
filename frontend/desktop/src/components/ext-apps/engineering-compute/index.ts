// Engineering compute platform — P0 ext-app card components.
//
// Card types registered here (consumed by `ExtAppCardHost`):
//   api_keys_table              -> AccessKeysTable
//   api_key_created             -> AccessKeyRevealOnce
//   api_key_create_form         -> ApiKeyCreateForm (LLM-prefilled minting form)
//   byok_grid                   -> BYOKGrid
//   byok_add_form               -> BYOKAddForm (secret-collection card)
//   usage_chart                 -> UsageChart
//   usage_table                 -> UsageTable
//   deployment_modes_overview   -> DeploymentModesOverview
//
// Shared primitives:
//   CopyableInline              -> masked-by-default click-to-copy affordance
//
// See: docs/ENGINEERING_COMPUTE_PLATFORM_PLAN.md §6 (card registry).

export { AccessKeysTable } from './AccessKeysTable';
export type {
  AccessKeysTableProps,
  AccessKeyRow,
  AccessKeyEnv,
  AccessKeyStatus,
} from './AccessKeysTable';

export { AccessKeyRevealOnce } from './AccessKeyRevealOnce';
export type { AccessKeyRevealOnceProps } from './AccessKeyRevealOnce';

export { BYOKGrid } from './BYOKGrid';
export type {
  BYOKGridProps,
  BYOKProviderTile,
  BYOKProviderKey,
  BYOKProviderStatus,
} from './BYOKGrid';

export { BYOKAddForm } from './BYOKAddForm';
export type { BYOKAddFormProps, BYOKAddFormProvider, BYOKStoredMarker } from './BYOKAddForm';

export { ApiKeyCreateForm } from './ApiKeyCreateForm';
export type {
  ApiKeyCreateFormProps,
  ApiKeyEnv as ApiKeyCreateEnv,
  ApiKeyResetPeriod,
  ApiKeyMintedMarker,
} from './ApiKeyCreateForm';

export { UsageChart } from './UsageChart';
export type {
  UsageChartProps,
  UsageChartPoint,
  UsageChartKind,
  UsageWindow,
  UsageGroupBy,
} from './UsageChart';

export { UsageTable } from './UsageTable';
export type {
  UsageTableProps,
  UsageRow,
  UsageMode,
  UsageStatus,
} from './UsageTable';

export { DeploymentModesOverview } from './DeploymentModesOverview';
export type { DeploymentModesOverviewProps } from './DeploymentModesOverview';

export { CopyableInline, mask } from './CopyableInline';
export type { CopyableInlineProps } from './CopyableInline';

import type { AccessKeysTableProps } from './AccessKeysTable';
import type { AccessKeyRevealOnceProps } from './AccessKeyRevealOnce';
import type { BYOKGridProps } from './BYOKGrid';
import type { BYOKAddFormProps } from './BYOKAddForm';
import type { ApiKeyCreateFormProps } from './ApiKeyCreateForm';
import type { UsageChartProps } from './UsageChart';
import type { UsageTableProps } from './UsageTable';
import type { DeploymentModesOverviewProps } from './DeploymentModesOverview';

/**
 * Discriminated union for engineering-compute ext-app cards. Producers (MCP
 * tools, backend handlers) construct these and the host dispatches by `type`.
 *
 * Each variant's `props` matches the props of the rendering component.
 */
export type EngineeringComputeCard =
  | { type: 'api_keys_table'; props: AccessKeysTableProps }
  | { type: 'api_key_created'; props: AccessKeyRevealOnceProps }
  | { type: 'api_key_create_form'; props: ApiKeyCreateFormProps }
  | { type: 'byok_grid'; props: BYOKGridProps }
  | { type: 'byok_add_form'; props: BYOKAddFormProps }
  | { type: 'usage_chart'; props: UsageChartProps }
  | { type: 'usage_table'; props: UsageTableProps }
  | { type: 'deployment_modes_overview'; props: DeploymentModesOverviewProps };

export type EngineeringComputeCardType = EngineeringComputeCard['type'];

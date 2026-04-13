export const SETUP_TUTOR_TARGET_IDS = {
  businessProfileSection: 'setup.business_profile.section',
  businessProfileNameInput: 'setup.business_profile.name_input',
  businessProfileIndustryInput: 'setup.business_profile.industry_input',
  businessProfileConfirmButton: 'setup.business_profile.confirm_button',
  freeTierSection: 'setup.free_tier.section',
  onboardingGoalSection: 'setup.goal.section',
  onboardingGoalChaseInvoices: 'setup.goal.chase_invoices',
  onboardingGoalReconcileBooks: 'setup.goal.reconcile_books',
  onboardingGoalReportingInsights: 'setup.goal.reporting_insights',
  integrationsSection: 'setup.integrations.section',
  integrationsAttio: 'setup.integrations.attio',
  integrationsStripe: 'setup.integrations.stripe',
  defaultWorkspaceSection: 'setup.default_workspace.section',
  defaultWorkspaceFinance: 'setup.default_workspace.finance',
  defaultWorkspaceEngineering: 'setup.default_workspace.engineering',
  defaultWorkspaceGrowth: 'setup.default_workspace.growth',
  defaultWorkspaceSaveButton: 'setup.default_workspace.save_button',
  enterWorkspaceSection: 'setup.enter_workspace.section',
  enterWorkspaceButton: 'setup.enter_workspace.button',
} as const;

export type SetupTutorTargetId =
  (typeof SETUP_TUTOR_TARGET_IDS)[keyof typeof SETUP_TUTOR_TARGET_IDS];

export interface SetupTutorTargetDescriptor {
  id: SetupTutorTargetId;
  label: string;
  step: string;
  kind: 'section' | 'control';
  actionHint?: string;
}

export const SETUP_TUTOR_TARGETS: SetupTutorTargetDescriptor[] = [
  {
    id: SETUP_TUTOR_TARGET_IDS.businessProfileSection,
    label: 'Confirm business profile section',
    step: 'business_profile_confirm',
    kind: 'section',
  },
  {
    id: SETUP_TUTOR_TARGET_IDS.businessProfileNameInput,
    label: 'Business name field',
    step: 'business_profile_confirm',
    kind: 'control',
    actionHint: 'type the business name here',
  },
  {
    id: SETUP_TUTOR_TARGET_IDS.businessProfileIndustryInput,
    label: 'Industry field',
    step: 'business_profile_confirm',
    kind: 'control',
    actionHint: 'type the industry here',
  },
  {
    id: SETUP_TUTOR_TARGET_IDS.businessProfileConfirmButton,
    label: 'Confirm profile button',
    step: 'business_profile_confirm',
    kind: 'control',
    actionHint: 'click to save the profile',
  },
  {
    id: SETUP_TUTOR_TARGET_IDS.freeTierSection,
    label: 'Free tier section',
    step: 'free_tier_active',
    kind: 'section',
  },
  {
    id: SETUP_TUTOR_TARGET_IDS.onboardingGoalSection,
    label: 'Onboarding goal section',
    step: 'onboarding_goal_select',
    kind: 'section',
  },
  {
    id: SETUP_TUTOR_TARGET_IDS.onboardingGoalChaseInvoices,
    label: 'Chase invoices goal',
    step: 'onboarding_goal_select',
    kind: 'control',
  },
  {
    id: SETUP_TUTOR_TARGET_IDS.onboardingGoalReconcileBooks,
    label: 'Reconcile books goal',
    step: 'onboarding_goal_select',
    kind: 'control',
  },
  {
    id: SETUP_TUTOR_TARGET_IDS.onboardingGoalReportingInsights,
    label: 'Reporting and insights goal',
    step: 'onboarding_goal_select',
    kind: 'control',
  },
  {
    id: SETUP_TUTOR_TARGET_IDS.integrationsSection,
    label: 'Connect integrations section',
    step: 'integration_connect',
    kind: 'section',
  },
  {
    id: SETUP_TUTOR_TARGET_IDS.integrationsAttio,
    label: 'Attio integration button',
    step: 'integration_connect',
    kind: 'control',
  },
  {
    id: SETUP_TUTOR_TARGET_IDS.integrationsStripe,
    label: 'Stripe integration button',
    step: 'integration_connect',
    kind: 'control',
  },
  {
    id: SETUP_TUTOR_TARGET_IDS.defaultWorkspaceSection,
    label: 'Default workspace section',
    step: 'domain_preferences',
    kind: 'section',
  },
  {
    id: SETUP_TUTOR_TARGET_IDS.defaultWorkspaceFinance,
    label: 'Finance workspace option',
    step: 'domain_preferences',
    kind: 'control',
  },
  {
    id: SETUP_TUTOR_TARGET_IDS.defaultWorkspaceEngineering,
    label: 'Engineering workspace option',
    step: 'domain_preferences',
    kind: 'control',
  },
  {
    id: SETUP_TUTOR_TARGET_IDS.defaultWorkspaceGrowth,
    label: 'Growth workspace option',
    step: 'domain_preferences',
    kind: 'control',
  },
  {
    id: SETUP_TUTOR_TARGET_IDS.defaultWorkspaceSaveButton,
    label: 'Save default workspace button',
    step: 'domain_preferences',
    kind: 'control',
  },
  {
    id: SETUP_TUTOR_TARGET_IDS.enterWorkspaceSection,
    label: 'Enter workspace section',
    step: 'enter_workspace',
    kind: 'section',
  },
  {
    id: SETUP_TUTOR_TARGET_IDS.enterWorkspaceButton,
    label: 'Enter workspace button',
    step: 'enter_workspace',
    kind: 'control',
  },
];

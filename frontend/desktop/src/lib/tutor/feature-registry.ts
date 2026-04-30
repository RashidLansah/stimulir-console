// ---------------------------------------------------------------------------
// Tutor Feature Registry
// ---------------------------------------------------------------------------
// Static constant defining every feature the tutor system can teach users
// about. Each entry carries enough metadata for the overlay renderer, the
// voice narration layer, and the LLM conversation context to operate without
// any additional lookups.
// ---------------------------------------------------------------------------

export type TutorFeatureCategory =
  | 'onboarding'
  | 'profile'
  | 'integrations'
  | 'team'
  | 'workflows'
  | 'workspace'
  | 'tasks';

export interface TutorFeature {
  /** Unique identifier used as the stable key across frontend and backend. */
  key: string;
  /** Human-readable name shown in UI chrome (tooltips, progress lists). */
  label: string;
  /** Logical grouping for filtering and progress tracking. */
  category: TutorFeatureCategory;
  /** Bumped when the feature changes enough to warrant re-teaching users. */
  version: number;
  /** Lower number = higher priority (taught first). */
  priority: number;
  /** Describes what "done" means so the backend can evaluate completion. */
  completionSignal: string;
  /** Routes where this feature is relevant (matched via startsWith). */
  routes: string[];
  /** Possible data-tutor-target-id values the overlay can point at. */
  targetIds: string[];
  /** Default instruction text rendered inside the cursor bubble. */
  instruction: string;
  /** Default TTS narration text -- warm and conversational, never robotic. */
  spokenHint: string;
  /** Context injected into the LLM when the user asks about this feature. */
  conversationContext: string;
  /** Keys of features that must be completed before this one unlocks. */
  prerequisiteKeys?: string[];
}

// ---------------------------------------------------------------------------
// Route constants
// ---------------------------------------------------------------------------

const CHAT_WORKSPACE = '/ops/*/chat';
const PROFILES = '/profiles';

// ---------------------------------------------------------------------------
// Feature definitions
// ---------------------------------------------------------------------------

const FEATURES: TutorFeature[] = [
  {
    key: 'profile_confirm',
    label: 'Confirm business profile',
    category: 'onboarding',
    version: 1,
    priority: 1,
    completionSignal: 'profile metadata.setup_draft is false',
    routes: [CHAT_WORKSPACE, PROFILES],
    targetIds: [
      'workspace.prompt.confirm-business-profile',
      'setup.business_profile.confirm_button',
      'profile.editor.tab.general',
    ],
    instruction: 'Confirm your business profile to get started.',
    spokenHint:
      "Let's get your profile confirmed so the workspace knows who you are.",
    conversationContext:
      'The user needs to confirm their business profile. This is the very first onboarding step. ' +
      'They should review the pre-filled business name and industry, correct anything that looks ' +
      'off, then press the confirm button. Once confirmed the profile exits draft mode and ' +
      'unlocks the rest of the setup flow.',
  },
  {
    key: 'integration_connect',
    label: 'Connect first integration',
    category: 'integrations',
    version: 1,
    priority: 2,
    completionSignal: 'at least one active integration',
    routes: [CHAT_WORKSPACE, PROFILES],
    targetIds: [
      'workspace.prompt.connect-first-integration',
      'setup.integrations.section',
      'profile.editor.tab.integrations',
    ],
    instruction: 'Connect your first integration to pull in live data.',
    spokenHint:
      "Now let's connect an integration -- this is how your workspace pulls in real data from tools like Xero or Stripe.",
    conversationContext:
      'The user should connect at least one external integration (e.g. Xero, QuickBooks, Stripe, ' +
      'Attio). Integrations are managed via OAuth through Nango. They can start from the workspace ' +
      'prompt card or from the Integrations tab inside the profile editor. Once one connection is ' +
      'active this step is complete.',
    prerequisiteKeys: ['profile_confirm'],
  },
  {
    key: 'team_invite',
    label: 'Invite first team member',
    category: 'team',
    version: 1,
    priority: 3,
    completionSignal: 'profile members > 1',
    routes: [PROFILES],
    targetIds: [
      'profile.editor.tab.team',
      'profile.team.invite_form',
    ],
    instruction: 'Invite a team member to collaborate on this workspace.',
    spokenHint:
      'You can invite teammates so they can review tasks and collaborate with you here.',
    conversationContext:
      'The user should invite at least one other person to the business profile. Team members can ' +
      'be added from the Team tab in the profile editor. Each member receives an email invitation ' +
      'and can be assigned a role (owner, admin, or member). The step completes when the profile ' +
      'has more than one member.',
    prerequisiteKeys: ['profile_confirm'],
  },
  {
    key: 'workflow_approval',
    label: 'Configure approval rules',
    category: 'workflows',
    version: 1,
    priority: 4,
    completionSignal: 'approval_workflows.requires_approval is set',
    routes: [PROFILES],
    targetIds: [
      'profile.editor.tab.workflows',
      'profile.workflows.approval_toggle',
    ],
    instruction: 'Set up approval rules so tasks need sign-off before they run.',
    spokenHint:
      'Approval rules let you decide which actions need a human thumbs-up before the agent runs them.',
    conversationContext:
      'The user should configure their approval workflow settings. This is done from the Workflows ' +
      'tab in the profile editor. Toggling "requires_approval" on ensures that certain task types ' +
      'are held for human review before the agent executes them. This step completes once the ' +
      'approval toggle has been explicitly set.',
    prerequisiteKeys: ['profile_confirm'],
  },
  {
    key: 'workspace_access',
    label: 'Enable AI workspaces',
    category: 'workflows',
    version: 1,
    priority: 5,
    completionSignal: 'at least one non-default workspace enabled',
    routes: [PROFILES],
    targetIds: [
      'profile.workflows.workspace_access',
    ],
    instruction: 'Enable the ops workspaces your team needs -- finance, engineering, or growth.',
    spokenHint:
      'Pick which ops workspaces to turn on. Each one gives the agent a different set of tools and context.',
    conversationContext:
      'The user can enable or disable AI ops workspaces (finance, engineering, growth) from the ' +
      'Workflows tab. By default only one workspace is active. Enabling additional workspaces unlocks ' +
      'workspace-specific tools, prompts, and task types. The step completes when at least one ' +
      'non-default workspace has been explicitly enabled.',
    prerequisiteKeys: ['profile_confirm'],
  },
  {
    key: 'first_task',
    label: 'Run first task from workspace',
    category: 'tasks',
    version: 1,
    priority: 6,
    completionSignal: 'task count > 0',
    routes: [CHAT_WORKSPACE],
    targetIds: [
      'workspace.prompt.run-first-task',
      'setup.enter_workspace.button',
    ],
    instruction: 'Kick off your first task to see the agent in action.',
    spokenHint:
      'Time to run your first task. Pick one of the suggested prompts or describe what you need and the agent will take it from there.',
    conversationContext:
      'The user should create and run their first task from the workspace. They can click a ' +
      'suggested prompt card or type a request directly into the chat composer. The agent will ' +
      'create a task, execute it (possibly with browser automation), and present results for ' +
      'review. The step completes when the business profile has at least one task.',
    prerequisiteKeys: ['profile_confirm'],
  },
  {
    key: 'composer_chat',
    label: 'Send first chat message',
    category: 'workspace',
    version: 1,
    priority: 7,
    completionSignal: 'user has sent at least 1 message',
    routes: [CHAT_WORKSPACE],
    targetIds: [
      'workspace.chat.composer',
    ],
    instruction: 'Type a message in the composer to start a conversation with the agent.',
    spokenHint:
      'Go ahead and type something in the chat. The agent is ready to help with whatever you need.',
    conversationContext:
      'The user should send their first message through the workspace chat composer. This can be a ' +
      'question, a task request, or just a greeting. The composer supports rich input including ' +
      'file attachments and voice. The step completes once any message has been sent.',
    prerequisiteKeys: ['profile_confirm'],
  },
  {
    key: 'first_artifact',
    label: 'Generate or export first artifact',
    category: 'workspace',
    version: 1,
    priority: 8,
    completionSignal: 'user has generated 1+ artifact',
    routes: [CHAT_WORKSPACE],
    targetIds: [
      'workspace.artifact.pane',
    ],
    instruction: 'Generate an artifact -- a report, document, or export -- from the workspace.',
    spokenHint:
      'Ask the agent to create something you can export, like a report or a document. It will show up in the artifact pane on the right.',
    conversationContext:
      'The user should trigger the creation of at least one artifact. Artifacts are generated when ' +
      'the agent produces structured output such as reports, spreadsheets, documents, or code. ' +
      'They appear in the artifact pane to the right of the chat. The user can also export them. ' +
      'The step completes when the user has generated at least one artifact.',
    prerequisiteKeys: ['composer_chat'],
  },
  {
    key: 'govern_mode',
    label: 'Use the Govern tab',
    category: 'workspace',
    version: 1,
    priority: 9,
    completionSignal: 'user has toggled to govern mode 1+ times',
    routes: [CHAT_WORKSPACE],
    targetIds: [
      'desktop.header.govern_tab',
    ],
    instruction: 'Switch to Govern mode to review and manage agent actions.',
    spokenHint:
      'Try switching to Govern mode. That is where you review what the agent has done and approve or reject its actions.',
    conversationContext:
      'The user should switch to the Govern tab at least once. Govern mode shows a task feed where ' +
      'the user can review, approve, or reject agent-executed actions. It provides audit trails ' +
      'and session replays. The toggle is in the desktop header. The step completes when the user ' +
      'has switched to govern mode at least once.',
    prerequisiteKeys: ['composer_chat'],
  },
  {
    key: 'domain_switch',
    label: 'Switch between ops workspaces',
    category: 'workspace',
    version: 1,
    priority: 10,
    completionSignal: 'user has used 2+ workspaces',
    routes: [CHAT_WORKSPACE],
    targetIds: [
      'desktop.header.domain_selector',
      'business.switcher.domain',
    ],
    instruction: 'Switch to a different ops workspace to explore what each one offers.',
    spokenHint:
      'Try switching between workspaces -- finance, engineering, or growth. Each one gives the agent a different toolkit.',
    conversationContext:
      'The user should switch between at least two ops workspaces (finance, engineering, growth). ' +
      'The workspace selector is in the desktop header and also available in the business switcher. ' +
      'Each workspace scopes the agent to different tools, integrations, and task types. The step ' +
      'completes when the user has accessed at least two different workspaces.',
    prerequisiteKeys: ['workspace_access'],
  },
];

// ---------------------------------------------------------------------------
// Exported registry and accessors
// ---------------------------------------------------------------------------

/** The full ordered array of tutor features. */
export const TUTOR_FEATURE_REGISTRY: TutorFeature[] = FEATURES;

/** Type-safe constant object of all feature keys. */
export const TUTOR_FEATURE_KEYS = {
  profile_confirm: 'profile_confirm',
  integration_connect: 'integration_connect',
  team_invite: 'team_invite',
  workflow_approval: 'workflow_approval',
  workspace_access: 'workspace_access',
  first_task: 'first_task',
  composer_chat: 'composer_chat',
  first_artifact: 'first_artifact',
  govern_mode: 'govern_mode',
  domain_switch: 'domain_switch',
} as const;

export type TutorFeatureKey = (typeof TUTOR_FEATURE_KEYS)[keyof typeof TUTOR_FEATURE_KEYS];

// Pre-built lookup map for O(1) access by key.
const featureByKey = new Map<string, TutorFeature>(
  FEATURES.map((f) => [f.key, f]),
);

/** Look up a single feature by its unique key. */
export function getTutorFeature(key: string): TutorFeature | undefined {
  return featureByKey.get(key);
}

/** Return all features relevant to a given route, sorted by priority (ascending). */
export function getTutorFeaturesForRoute(route: string): TutorFeature[] {
  const normalized = route.replace(/\/$/, '') || '/';

  return FEATURES
    .filter((f) => f.routes.some((pattern) => matchRoute(pattern, normalized)))
    .sort((a, b) => a.priority - b.priority);
}

// ---------------------------------------------------------------------------
// Internal route matching
// ---------------------------------------------------------------------------

function matchRoute(pattern: string, route: string): boolean {
  if (pattern === route) return true;

  // Split both into segments and compare, treating * as single-segment wildcard.
  const patternParts = pattern.split('/');
  const routeParts = route.split('/');

  if (patternParts.length !== routeParts.length) return false;

  return patternParts.every(
    (seg, i) => seg === '*' || seg === routeParts[i],
  );
}

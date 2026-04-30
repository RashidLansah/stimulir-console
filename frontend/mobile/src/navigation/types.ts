import type { NavigatorScreenParams } from '@react-navigation/native';

import type { OpsWorkspace } from '../lib/ops-domain';

export type MoreStackParamList = {
  MoreHome: { opsWorkspace?: OpsWorkspace; opsDomain?: OpsWorkspace } | undefined;
  ManageProfiles: { openCreate?: boolean } | undefined;
};

export type MainTabParamList = {
  Home: { opsWorkspace?: OpsWorkspace; opsDomain?: OpsWorkspace } | undefined;
  Inbox: { opsWorkspace?: OpsWorkspace; opsDomain?: OpsWorkspace } | undefined;
  Live: { opsWorkspace?: OpsWorkspace; opsDomain?: OpsWorkspace } | undefined;
  More: NavigatorScreenParams<MoreStackParamList> | undefined;
};

export type RootStackParamList = {
  SignIn: undefined;
  Main: NavigatorScreenParams<MainTabParamList> | undefined;
  TaskDetail: { taskId: string; opsWorkspace?: OpsWorkspace; opsDomain?: OpsWorkspace; focusAsk?: boolean };
  ManagedAuth: { url: string; title?: string; requestId?: string } | undefined;
  ChatThreadNew: {
    opsWorkspace?: OpsWorkspace;
    opsDomain?: OpsWorkspace;
    taskId?: string;
    taskIds?: string[];
    prompt?: string;
    title?: string;
    source?: 'home' | 'inbox' | 'task';
  };
  ChatThreadSession: { opsWorkspace?: OpsWorkspace; opsDomain?: OpsWorkspace; sessionId: string; title?: string; source?: 'home' | 'inbox' | 'task' };
  WebApp: { url?: string } | undefined;
};

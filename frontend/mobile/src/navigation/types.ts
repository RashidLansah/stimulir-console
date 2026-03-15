import type { NavigatorScreenParams } from '@react-navigation/native';

import type { OpsDomain } from '../lib/ops-domain';

export type MoreStackParamList = {
  MoreHome: { opsDomain?: OpsDomain } | undefined;
  ManageProfiles: { openCreate?: boolean } | undefined;
};

export type MainTabParamList = {
  Home: { opsDomain?: OpsDomain } | undefined;
  Inbox: { opsDomain?: OpsDomain } | undefined;
  Live: { opsDomain?: OpsDomain } | undefined;
  More: NavigatorScreenParams<MoreStackParamList> | undefined;
};

export type RootStackParamList = {
  SignIn: undefined;
  Main: NavigatorScreenParams<MainTabParamList> | undefined;
  TaskDetail: { taskId: string; opsDomain?: OpsDomain; focusAsk?: boolean };
  ManagedAuth: { url: string; title?: string; requestId?: string } | undefined;
  ChatThreadNew: {
    opsDomain: OpsDomain;
    taskId?: string;
    taskIds?: string[];
    prompt?: string;
    title?: string;
    source?: 'home' | 'inbox' | 'task';
  };
  ChatThreadSession: { opsDomain: OpsDomain; sessionId: string; title?: string; source?: 'home' | 'inbox' | 'task' };
  WebApp: { url?: string } | undefined;
};

export type RootStackParamList = {
  WebApp: undefined;
  // Legacy native screens kept for now (not linked from UI)
  SignIn: undefined;
  Main: undefined;
  TaskDetail: { taskId: string };
  ContextStudio: { taskId: string };
};

export type MainTabParamList = {
  Tasks: undefined;
  Inbox: undefined;
  Settings: undefined;
};

import { createContext, useContext } from 'react';

type MobileNavContextValue = {
  basePath: string;
};

const MobileNavContext = createContext<MobileNavContextValue | null>(null);

export function MobileNavProvider({ basePath, children }: { basePath: string; children: React.ReactNode }) {
  return <MobileNavContext.Provider value={{ basePath }}>{children}</MobileNavContext.Provider>;
}

export function useMobileBasePath(): string {
  const ctx = useContext(MobileNavContext);
  if (!ctx) throw new Error('useMobileBasePath must be used within <MobileNavProvider>');
  return ctx.basePath;
}

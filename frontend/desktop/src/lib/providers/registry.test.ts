import { describe, expect, it } from 'vitest';
import { getProvider } from './registry';
import { PROVIDER_ICONS } from '@/lib/types/integration';

describe('provider registry MCP logos', () => {
  it('exposes static assets for MCP providers used in profile snippets', () => {
    expect(PROVIDER_ICONS.google_workspace).toBe('/assets/integrations/google.svg');
    expect(PROVIDER_ICONS.github_mcp).toBe('/assets/integrations/github.svg');
    expect(PROVIDER_ICONS.linear_mcp).toBe('/assets/integrations/linear.svg');
    expect(PROVIDER_ICONS.notion_mcp).toBe('/assets/integrations/notion.svg');
  });

  it('resolves MCP providers through the shared provider registry', () => {
    expect(getProvider('google_workspace').logo).toBe('/assets/integrations/google.svg');
    expect(getProvider('github_mcp').logo).toBe('/assets/integrations/github.svg');
    expect(getProvider('linear_mcp').logo).toBe('/assets/integrations/linear.svg');
    expect(getProvider('notion_mcp').logo).toBe('/assets/integrations/notion.svg');
  });
});

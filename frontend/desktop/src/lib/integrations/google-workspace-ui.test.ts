import { describe, expect, it } from 'vitest';

import {
  describeGoogleWorkspaceConnection,
  extractApiErrorDetail,
  googleWorkspaceMissingCapabilityLabels,
} from './google-workspace-ui';

describe('google workspace ui helpers', () => {
  it('collapses missing scopes into capability labels', () => {
    expect(
      googleWorkspaceMissingCapabilityLabels([
        'https://www.googleapis.com/auth/gmail.readonly',
        'https://www.googleapis.com/auth/gmail.send',
        'https://www.googleapis.com/auth/documents',
        'https://www.googleapis.com/auth/drive.file',
        'https://www.googleapis.com/auth/spreadsheets.readonly',
      ]),
    ).toEqual(['Gmail', 'Google Sheets', 'Google Docs']);
  });

  it('describes reconnect state with connected email and missing capabilities', () => {
    expect(
      describeGoogleWorkspaceConnection({
        connected: true,
        connected_email: 'tosin94.td@gmail.com',
        missing_scopes: [
          'https://www.googleapis.com/auth/documents',
          'https://www.googleapis.com/auth/spreadsheets',
        ],
      }),
    ).toEqual({
      label: 'Needs reconnect',
      connected: false,
      needsReconnect: true,
      detail:
        'Connected as tosin94.td@gmail.com, but missing Google Sheets and Google Docs. Reconnect to finish chat, scheduling, and export actions.',
    });
  });

  it('describes reconnect state for stale connections without stored scope metadata', () => {
    expect(
      describeGoogleWorkspaceConnection({
        connected: true,
        connected_email: 'tosin94.td@gmail.com',
        scope_metadata_available: false,
        missing_scopes: [],
      }),
    ).toEqual({
      label: 'Needs reconnect',
      connected: false,
      needsReconnect: true,
      detail:
        'Connected as tosin94.td@gmail.com, but this connection was saved without Google access metadata. Reconnect once to refresh Gmail, Calendar, Google Sheets, and Google Docs access.',
    });
  });

  it('extracts structured and html api errors into readable text', () => {
    expect(
      extractApiErrorDetail({
        response: { data: { detail: 'redirect_uri_mismatch' }, status: 400 },
      }, 'Failed to start OAuth'),
    ).toBe('redirect_uri_mismatch');

    expect(
      extractApiErrorDetail({
        response: {
          data: {
            success: false,
            error: {
              message: 'Google OAuth client is not configured.',
            },
          },
          status: 400,
        },
      }, 'Failed to start OAuth'),
    ).toBe('Google OAuth client is not configured.');

    expect(
      extractApiErrorDetail({
        response: {
          data: '<html><body><h1>500 Internal Server Error</h1><p>duplicate key value</p></body></html>',
          status: 500,
          statusText: 'Internal Server Error',
        },
      }, 'Failed to start OAuth'),
    ).toContain('500 Internal Server Error');
  });
});

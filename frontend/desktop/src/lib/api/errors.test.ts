import { describe, expect, it } from 'vitest';

import { extractApiErrorMessage } from './errors';

describe('extractApiErrorMessage', () => {
  it('extracts FastAPI string details', () => {
    expect(
      extractApiErrorMessage({
        response: { data: { detail: 'Not Found' }, status: 404 },
      }),
    ).toBe('Not Found');
  });

  it('extracts structured FastAPI details without rendering object text', () => {
    expect(
      extractApiErrorMessage({
        response: {
          data: {
            detail: {
              message: 'Product hybrie-mi-metered does not exist',
              code: 'product_not_found',
            },
          },
          status: 404,
        },
      }),
    ).toBe('Product hybrie-mi-metered does not exist');
  });

  it('falls back to HTTP status when no readable body exists', () => {
    expect(
      extractApiErrorMessage({
        response: { data: { detail: { unknown: true } }, status: 502, statusText: 'Bad Gateway' },
      }, 'Billing action failed'),
    ).toBe('Billing action failed (HTTP 502 Bad Gateway)');
  });
});

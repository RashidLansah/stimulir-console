import { describe, expect, it } from 'vitest';
import { parseMobileEntityId } from './entity-id';

describe('parseMobileEntityId', () => {
  it('parses growth-signal:<uuid>', () => {
    expect(parseMobileEntityId('growth-signal:abc')).toEqual({ kind: 'growth-signal', id: 'abc' });
    expect(parseMobileEntityId('growth_signal:def')).toEqual({ kind: 'growth-signal', id: 'def' });
  });

  it('parses growth-lead:<uuid>', () => {
    expect(parseMobileEntityId('growth-lead:xyz')).toEqual({ kind: 'growth-lead', id: 'xyz' });
    expect(parseMobileEntityId('growth_lead:uvw')).toEqual({ kind: 'growth-lead', id: 'uvw' });
  });

  it('treats plain ids as tasks', () => {
    expect(parseMobileEntityId('54916f0d-8ddc-453e-8efa-d8d2a9c15c08')).toEqual({
      kind: 'task',
      id: '54916f0d-8ddc-453e-8efa-d8d2a9c15c08',
    });
  });

  it('treats unknown prefixes as tasks', () => {
    expect(parseMobileEntityId('foo:bar')).toEqual({ kind: 'task', id: 'foo:bar' });
  });
});

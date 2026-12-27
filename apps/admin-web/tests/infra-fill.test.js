import { describe, expect, it } from 'vitest';
import { free, destinationState, usage } from '../src/features/panel-operations/infra.tsx';

const panel = { is_enabled: true, kind: 'pasarguard', health_status: 'healthy' };
const slot = (info) => ({
  is_enabled: true,
  capacity: 10,
  active_accounts: 2,
  target: { group_ids: [1] },
  capacity_info: info,
});

describe('free room is what checkout would sell', () => {
  it('counts panel users and reserved places, not only own accounts', () => {
    expect(free(slot({ used: 9 }))).toBe(1);
    expect(usage(slot({ used: 9 }))).toBe(0.9);
    expect(destinationState(slot({ used: 10 }), panel).key).toBe('full');
  });

  it('never presents an unknown fill as free room', () => {
    expect(free(slot({ used: 2, usage_unknown: true }))).toBe(0);
  });
});

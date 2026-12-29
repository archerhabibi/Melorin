import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { DestinationForm } from '../src/features/panels/DestinationForm.tsx';

const json = (body, status = 200) => new Response(JSON.stringify(body), { status });
const panel = { id: 'p1', name: 'PG', kind: 'pasarguard', is_enabled: true, health_status: 'healthy' };
const group = (extra = {}) => ({
  id: 'd1',
  name: 'آلمان',
  panel_id: 'p1',
  location: null,
  capacity: 500,
  allow_test: true,
  is_enabled: true,
  active_accounts: 3,
  total_accounts: 3,
  target: { group_ids: [2] },
  target_type: 'group',
  capacity_source: 'panel',
  ...extra,
});

function show(destination) {
  const writes = [];
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, options = {}) => {
    const method = options.method || url.method || 'GET';
    if (method === 'GET') return json({ kind: 'pasarguard', groups: [], templates: [] });
    writes.push({ method, body: JSON.parse(options.body ?? (await url.text())) });
    return json({});
  });
  const infra = {
    panels: { rows: [panel] },
    products: { rows: [], failed: false },
    idx: { destinationsByPanel: new Map(), groupsByDestination: new Map() },
  };
  render(
    <DestinationForm
      api={{ base: 'http://core.test' }}
      infra={infra}
      panel={panel}
      destination={destination}
      toast={vi.fn()}
      onClose={vi.fn()}
      onSaved={vi.fn()}
    />,
  );
  return writes;
}
const save = () => userEvent.click(screen.getByRole('button', { name: /ذخیره تغییرات/ }));
const choice = (name) => screen.getByRole('radio', { name });

afterEach(() => vi.restoreAllMocks());

describe('who fills a destination', () => {
  it('shows the stored choice of a group destination and sends only the change', async () => {
    const writes = show(group());
    expect(choice('همهٔ کاربران گروه در پنل').getAttribute('aria-checked')).toBe('true');
    await userEvent.click(choice('فقط اکانت‌های فعال Melorin'));
    await save();
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0]).toEqual({ method: 'PATCH', body: { capacity_source: 'melorin' } });
  });

  it('can go back to the panel count', async () => {
    const writes = show(group({ capacity_source: 'melorin' }));
    await userEvent.click(choice('همهٔ کاربران گروه در پنل'));
    await save();
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0].body).toEqual({ capacity_source: 'panel' });
  });

  it('offers no choice where the panel cannot count the destination', () => {
    show(group({ target: { user_template_id: 2 }, target_type: 'template', capacity_source: 'melorin' }));
    expect(screen.queryByRole('radio', { name: 'فقط اکانت‌های فعال Melorin' })).toBeNull();
  });
});

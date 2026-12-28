import { describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { DestinationsView } from '../src/features/panels/DestinationsView.tsx';

const panel = { id: 'p1', name: 'PG', kind: 'pasarguard', is_enabled: true, health_status: 'healthy' };
const destination = (id, name, extra = {}) => ({
  id,
  name,
  panel_id: 'p1',
  is_enabled: true,
  capacity: 500,
  active_accounts: 12,
  target: { group_ids: [2] },
  destination_health: { group_names: { 2: 'VIP1' } },
  capacity_info: { used: 14 },
  ...extra,
});
const show = (rows, extra = {}) => {
  const props = { onEdit: vi.fn(), onToggle: vi.fn(), onPanels: vi.fn() };
  render(
    <DestinationsView
      rows={rows}
      panelById={new Map([['p1', panel]])}
      bundlesOf={new Map([['d1', [{ name: 'اقتصادی' }, { name: 'ویژه' }]]])}
      busy={new Set()}
      {...props}
      {...extra}
    />,
  );
  return props;
};
const row = (name) => within(screen.getByTitle(name).closest('li'));

describe('destinations tab', () => {
  it('shows the panel object, the shared fill and every bundle selling the destination', () => {
    show([destination('d1', 'آلمان')]);
    expect(screen.getAllByTitle('آلمان')).toHaveLength(1);
    const r = row('آلمان');
    expect(r.getByText(/PG/).textContent).toContain('VIP1');
    expect(r.getByText('۱۴ از ۵۰۰')).toBeTruthy();
    expect(r.getByText(/در بسته‌ها: اقتصادی، ویژه/)).toBeTruthy();
    expect(r.getByText('آماده فروش')).toBeTruthy();
  });

  it('gives the server reason and never shows an unknown fill as free room', () => {
    show([
      destination('d2', 'هلند', {
        sale_blocker: 'مصرف پنل نامعلوم است',
        capacity_info: { usage_unknown: true, used: 0 },
      }),
    ]);
    const r = row('هلند');
    expect(r.getByText('مصرف پنل نامعلوم است')).toBeTruthy();
    expect(r.getByText('نامعلوم از ۵۰۰')).toBeTruthy();
    expect(r.getByText(/در هیچ بسته‌ای نیست/)).toBeTruthy();
  });

  it('shows paid places that are still waiting for their account', () => {
    show([destination('d1', 'آلمان', { capacity_info: { used: 15, reserved: 1 } })]);
    expect(row('آلمان').getByText('۱۵ از ۵۰۰ (۱ رزرو در انتظار ساخت)')).toBeTruthy();
  });

  it('filters by sale state and sends the switch and edit actions for that destination', async () => {
    const user = userEvent.setup();
    const blocked = destination('d2', 'هلند', { is_enabled: false });
    const props = show([destination('d1', 'آلمان'), blocked]);
    await user.click(screen.getByRole('button', { name: /غیرقابل فروش/ }));
    expect(screen.queryByTitle('آلمان')).toBeNull();
    await user.click(screen.getByRole('switch', { name: 'فعال‌سازی هلند' }));
    expect(props.onToggle).toHaveBeenCalledWith(blocked, true);
    await user.click(screen.getByRole('button', { name: 'ویرایش' }));
    expect(props.onEdit).toHaveBeenCalledWith(blocked);
  });

  it('sends an empty screen back to the connected panels', async () => {
    const props = show([]);
    await userEvent.setup().click(screen.getByRole('button', { name: 'رفتن به پنل‌های متصل' }));
    expect(props.onPanels).toHaveBeenCalled();
  });
});

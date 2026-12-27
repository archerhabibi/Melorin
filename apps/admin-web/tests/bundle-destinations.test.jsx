import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { GroupDrawer } from '../src/features/catalog/bundles/BundleDrawer.tsx';

const panels = [{ id: 'p', name: 'P', kind: 'pasarguard', is_enabled: true, health_status: 'healthy' }];
const destination = (id, extra = {}) => ({
  id,
  panel_id: 'p',
  panel_name: 'P',
  name: `گروه ${id}`,
  is_enabled: true,
  sellable: true,
  target_type: 'group',
  capacity: 10,
  capacity_info: { used: 2, live_accounts: 1, usage_unknown: false },
  ...extra,
});
const destinations = [destination('a'), destination('b'), destination('off', { is_enabled: false })];
const show = (list = destinations) =>
  render(
    <GroupDrawer
      panels={panels}
      destinations={list}
      products={[]}
      resellerStores={[]}
      call={vi.fn()}
      toast={vi.fn()}
      onSubmit={vi.fn()}
    />,
  );
const radio = (name) => screen.getByRole('radio', { name });

describe('destinations of a bundle', () => {
  it('asks how a destination is chosen beside the list, not under more settings', () => {
    show();
    expect(radio('خودکار')).toBeTruthy();
    expect(radio('کمترین اکانت فعال')).toBeTruthy();
    fireEvent.click(radio('انتخاب مشتری'));
    expect(screen.queryByRole('radio', { name: 'کمترین اکانت فعال' })).toBeNull();
  });

  it('adds every ready destination in one step and takes them all out again', () => {
    show();
    fireEvent.click(screen.getByRole('button', { name: /افزودن همهٔ ۲ مقصد آماده/ }));
    expect(screen.getByText('۲ مقصد در بسته')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'برداشتن همه' }));
    expect(screen.queryByText('۲ مقصد در بسته')).toBeNull();
  });

  it('shows the number the fewest-accounts method compares only while it is chosen', () => {
    show();
    expect(screen.queryAllByText(/۱ فعال/)).toHaveLength(0);
    fireEvent.click(radio('کمترین اکانت فعال'));
    expect(screen.getAllByText(/۱ فعال/).length).toBeGreaterThan(0);
  });

  it('warns when the fewest-accounts method would compare two different counts', () => {
    show([
      destination('a', { capacity_info: { used: 2, live_accounts: 1, source: 'panel' } }),
      destination('t', { target_type: 'template', capacity_info: { used: 0, live_accounts: 0, source: 'melorin' } }),
    ]);
    const warning = () => screen.queryByText(/دسته‌ی دوم خالی‌تر/);
    fireEvent.click(screen.getByRole('button', { name: /افزودن همهٔ ۲ مقصد آماده/ }));
    expect(warning()).toBeNull(); // round robin does not compare counts
    fireEvent.click(radio('کمترین اکانت فعال'));
    expect(warning()).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'برداشتن همه' }));
    expect(warning()).toBeNull();
  });
});

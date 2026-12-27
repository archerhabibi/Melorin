import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { SalesPath } from '../src/features/catalog/bundles/SalesPath.tsx';

const show = (extra = {}) =>
  render(
    <SalesPath
      selectionMode="manual"
      namingMode="automatic"
      enabled
      destinationIds={['d1', 'd2']}
      labels={{ d1: 'آلمان' }}
      isReady={() => true}
      {...extra}
    />,
  );
const text = () => screen.getByRole('region', { name: 'مسیر خرید مشتری' }).textContent;

describe('sales path preview', () => {
  it('offers the labels a customer sees, with the core fallback for an unlabelled destination', () => {
    show();
    expect(text()).toContain('مقصد را خودش انتخاب می‌کند: آلمان، گزینه 2');
  });

  it('does not ask when only one destination is ready', () => {
    show({ isReady: (id) => id === 'd1' });
    expect(text()).toContain('تنها گزینه آماده «آلمان»');
  });

  it('says the bundle is not shown when nothing is ready or it is switched off', () => {
    show({ isReady: () => false });
    expect(text()).toContain('بسته به مشتری نشان داده نمی‌شود');
    expect(screen.queryByRole('list')).toBeNull();
  });

  it('describes an automatic bundle with a custom name', () => {
    show({ selectionMode: 'automatic', namingMode: 'custom' });
    expect(text()).toContain('مقصد خودکار از میان ۲ مقصد آماده');
    expect(text()).toContain('نام کاربری دلخواه');
  });

  it('names the distribution method of an automatic bundle', () => {
    show({ selectionMode: 'automatic', balancing: 'least_active' });
    expect(text()).toContain('با روش «کمترین اکانت فعال»');
  });

  it('neither offers nor numbers a membership that is switched off', () => {
    show({ labels: {}, members: [{ destination_id: 'd1', is_enabled: false }], destinationIds: ['d1', 'd2', 'd3'] });
    expect(text()).toContain('مقصد را خودش انتخاب می‌کند: گزینه 1، گزینه 2');
  });

  it('does not offer a destination that reached its limit in this bundle, and keeps the numbering', () => {
    show({ labels: {}, members: [{ destination_id: 'd1', sales_limit: 3, sold_count: 3 }] });
    expect(text()).toContain('تنها گزینه آماده «گزینه 2»');
  });

  it('says a sold out bundle is not shown', () => {
    show({ soldOut: true });
    expect(text()).toContain('سقف فروش بسته تکمیل شده');
  });

  it('hides a switched off bundle', () => {
    show({ enabled: false });
    expect(text()).toContain('بسته خاموش است');
  });
});

import { describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { PanelSection } from '../src/features/panels/PanelSection.tsx';
import { GroupList } from '../src/features/panels/GroupList.tsx';
import { TargetPicker } from '../src/features/panels/TargetPicker.tsx';
import { describeTarget, lacksNames, placementSummary, storedListing } from '../src/features/panels/targets.ts';

const plain = (s) => s.replace(/[\u2068\u2069]/g, '');

describe('server destination labels', () => {
  const names = storedListing({ group_names: { 2: 'VIP1', 3: 'VIP2', 11: 'VIP10' } });

  it('reads groups by the names the health check stored', () => {
    expect(plain(describeTarget({ group_ids: [2, 3, 11] }, names))).toBe('گروه VIP1، VIP2، VIP10');
  });

  it('keeps the id for a group whose name is unknown', () => {
    expect(plain(describeTarget({ group_ids: [2, 99] }, names))).toBe('گروه VIP1، ۹۹');
    expect(describeTarget({ group_ids: [2, 3] }, storedListing(null))).toBe('گروه ۲، ۳');
  });

  it('shortens a long list to the first names and a count', () => {
    expect(plain(describeTarget({ group_ids: [2, 3, 11, 12, 13] }, names, 3))).toBe(
      'گروه VIP1، VIP2، VIP10 و ۲ مورد دیگر',
    );
  });

  it('never labels a template with a group of the same id', () => {
    expect(describeTarget({ user_template_id: 2 }, names)).toBe('تمپلیت ۲');
    const stored = storedListing({ template_names: { 2: 'Monthly' } });
    expect(plain(describeTarget({ user_template_id: 2 }, stored))).toBe('تمپلیت Monthly');
  });
});

describe('server cards of a PasarGuard panel', () => {
  const panel = { id: 'p1', name: 'PG', kind: 'pasarguard', base_url: 'https://pg.example.com', is_enabled: true };
  const server = (health) => ({
    id: 's1',
    panel_id: 'p1',
    name: 'main',
    is_enabled: true,
    capacity: 500,
    active_accounts: 0,
    target: { group_ids: [2, 3] },
    destination_health: health,
  });
  const show = (health) =>
    render(
      <PanelSection
        api={{ base: 'http://core.test' }}
        p={panel}
        destinations={[server(health)]}
        stat={{ n: 1, capacity: 500, active: 0 }}
        destBusy={new Set()}
        groups={[]}
      />,
    );
  const mockListing = () =>
    vi.spyOn(globalThis, 'fetch').mockImplementation(
      async () =>
        new Response(
          JSON.stringify({
            groups: [
              { id: 2, name: 'VIP1' },
              { id: 3, name: 'VIP2' },
            ],
            templates: [],
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        ),
    );
  const badge = () => plain(screen.getByTitle(/ساخت اکانت روی:/).textContent);

  it('says which names are missing', () => {
    const known = storedListing({ group_names: { 2: 'VIP1' } });
    expect(lacksNames({ group_ids: [2] }, known)).toBe(false);
    expect(lacksNames({ group_ids: [2, 3] }, known)).toBe(true);
    expect(lacksNames({ user_template_id: 2 }, known)).toBe(true);
    expect(lacksNames(null, known)).toBe(false);
  });

  it('asks the panel once when no check has stored the names yet', async () => {
    const fetch = mockListing();
    show(null);
    await waitFor(() => expect(badge()).toBe('گروه VIP1، VIP2'));
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it('does not ask the panel when the stored names are complete', () => {
    const fetch = mockListing();
    show({ group_names: { 2: 'VIP1', 3: 'VIP2' } });
    expect(badge()).toBe('گروه VIP1، VIP2');
    expect(fetch).not.toHaveBeenCalled();
  });
});

describe('a panel without any destination yet', () => {
  const show = (kind, onWizard = vi.fn()) =>
    render(
      <PanelSection
        api={{ base: 'http://core.test' }}
        p={{ id: 'p1', name: 'PG', kind, base_url: 'https://pg.example.com', is_enabled: true }}
        destinations={[]}
        stat={{ n: 0, capacity: 0, active: 0 }}
        destBusy={new Set()}
        groups={[]}
        onWizard={onWizard}
      />,
    );

  it('offers one destination per group right away', () => {
    const onWizard = vi.fn();
    show('pasarguard', onWizard);
    screen.getByRole('button', { name: 'ساخت از روی گروه/اینباندها' }).click();
    expect(onWizard).toHaveBeenCalledWith(expect.objectContaining({ id: 'p1' }));
  });

  it('does not offer it for a panel kind that has nothing to list', () => {
    show('upstream_bot');
    expect(screen.getByRole('button', { name: 'افزودن اولین مقصد' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'ساخت از روی گروه/اینباندها' })).toBeNull();
  });
});

describe('names beyond the server card', () => {
  it('shows the names an account was created with', () => {
    const snapshot = { target: { group_ids: [2, 3] }, group_names: { 2: 'VIP1', 3: 'VIP2' } };
    expect(plain(placementSummary(snapshot).target)).toBe('گروه VIP1، VIP2');
    expect(placementSummary({ target: { group_ids: [2] } }).target).toBe('گروه ۲');
  });

  it('marks a group an old destination covers without withholding it from the wizard', () => {
    const onChange = vi.fn();
    render(
      <GroupList
        groups={[{ id: 2, name: 'VIP1', used_by: [], legacy_of: [{ id: 's1', name: 'main' }] }]}
        values={[]}
        onChange={onChange}
        eligible={(g) => !g.used_by?.length}
      />,
    );
    expect(screen.getByText('زیر پوشش مقصد قدیمیِ فروخته‌نشدنی «main»')).toBeTruthy();
    screen.getByRole('button', { name: 'انتخاب همه' }).click();
    expect(onChange).toHaveBeenCalledWith([2]);
  });
});

describe('destination type tabs', () => {
  it.each([
    ['گروه', 'تمپلیت', { group_ids: [2] }],
    ['تمپلیت', 'گروه', { user_template_id: 7, limits_from: 'template' }],
  ])('keeps the choice when the open tab «%s» is clicked again', (tab, other, value) => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(() => new Promise(() => {}));
    const onChange = vi.fn();
    render(
      <TargetPicker
        api={{ base: 'http://core.test' }}
        panel={{ id: 'p1', kind: 'pasarguard' }}
        value={value}
        onChange={onChange}
      />,
    );

    screen.getByRole('radio', { name: tab }).click();
    expect(onChange).not.toHaveBeenCalled();
    screen.getByRole('radio', { name: other }).click();
    expect(onChange).toHaveBeenCalledWith(null);
    expect(screen.queryByRole('radio', { name: 'ارث‌بری از پنل' })).toBeNull();
  });
});

describe('a destination names exactly one panel object', () => {
  const answer = (body) =>
    vi
      .spyOn(globalThis, 'fetch')
      .mockImplementation(
        async () =>
          new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } }),
      );
  const groups = [
    { id: 2, name: 'VIP1' },
    { id: 3, name: 'VIP2' },
  ];
  const pick = (kind, onChange, value = null) =>
    render(
      <TargetPicker
        api={{ base: 'http://core.test' }}
        panel={{ id: 'p1', kind, config: { group_ids: [2] } }}
        value={value}
        onChange={onChange}
      />,
    );

  it('replaces the chosen group instead of adding to it, and preselects nothing from the panel', async () => {
    answer({ groups, templates: [] });
    const onChange = vi.fn();
    pick('pasarguard', onChange, { group_ids: [2] });
    const other = await screen.findByRole('radio', { name: /VIP2/ });
    other.click();
    expect(onChange).toHaveBeenLastCalledWith({ group_ids: [3] });
    expect(screen.queryByRole('button', { name: 'انتخاب همه' })).toBeNull();
    expect(plain(document.body.textContent)).not.toContain('اکنون:');
  });

  it('replaces the chosen inbound of a Sanaei panel', async () => {
    answer({
      inbounds: [
        { id: 4, remark: 'de' },
        { id: 5, remark: 'nl' },
      ],
    });
    const onChange = vi.fn();
    pick('sanaei', onChange, { inbound_ids: [4] });
    (await screen.findByRole('button', { name: /nl/ })).click();
    expect(onChange).toHaveBeenLastCalledWith({ inbound_ids: [5] });
  });
});

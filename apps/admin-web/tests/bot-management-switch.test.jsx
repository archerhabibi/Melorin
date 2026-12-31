import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import BotManagementSwitch from '../src/features/stores/BotManagementSwitch.tsx';

const json = (body, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const KEY = 'reseller.bot_management_enabled';

afterEach(() => vi.restoreAllMocks());

describe('platform switch for store management in reseller bots', () => {
  it('shows off by default and saves what the administrator chooses', async () => {
    const call = vi.fn(async (path, init = {}) => json(init.method === 'PUT' ? { ok: true } : { [KEY]: false }));
    render(<BotManagementSwitch call={call} toast={() => {}} />);
    const sw = await screen.findByRole('switch');
    expect(sw).toHaveAttribute('aria-checked', 'false');
    await userEvent.click(sw);
    await waitFor(() => expect(sw).toHaveAttribute('aria-checked', 'true'));
    expect(call).toHaveBeenLastCalledWith(`/api/v1/admin/settings/${KEY}`, { method: 'PUT', body: '{"value":true}' });
  });

  it('keeps the old value and says why when saving is refused', async () => {
    const call = vi.fn(async (path, init = {}) =>
      init.method === 'PUT'
        ? json({ error: { message: 'نقش شما اجازه‌ی این کار را ندارد.' } }, 403)
        : json({ [KEY]: false }),
    );
    render(<BotManagementSwitch call={call} toast={() => {}} />);
    await userEvent.click(await screen.findByRole('switch'));
    expect(await screen.findByText(/اجازه‌ی این کار/)).toBeInTheDocument();
    expect(screen.getByRole('switch')).toHaveAttribute('aria-checked', 'false');
  });

  it('is absent for a role that may not see system settings', async () => {
    const call = vi.fn(async () => json({}, 403));
    const { container } = render(<BotManagementSwitch call={call} toast={() => {}} />);
    await waitFor(() => expect(call).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });

  it('does not mistake a failed load for "off"', async () => {
    const call = vi.fn(async () => json({}, 500));
    render(<BotManagementSwitch call={call} toast={() => {}} />);
    expect(await screen.findByText(/خوانده نشد/)).toBeInTheDocument();
    expect(screen.queryByRole('switch')).not.toBeInTheDocument();
  });
});

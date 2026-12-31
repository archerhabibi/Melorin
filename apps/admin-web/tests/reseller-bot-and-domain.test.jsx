import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Editor } from '../src/features/stores/ResellerParts.tsx';
import { DialogHost } from '../src/shared/ui.tsx';

const json = (body) => new Response(JSON.stringify(body), { headers: { 'Content-Type': 'application/json' } });
const store = (over = {}) => ({
  id: 'r1',
  name: 'Shop',
  slug: 'shop',
  domain: 'old.example.com',
  status: 'active',
  site_enabled: true,
  bot: { enabled: true, has_token: false, state: 'no_token' },
  ...over,
});

afterEach(() => vi.restoreAllMocks());

describe('reseller drawer: bot token and domain', () => {
  it('keeps an unsaved domain when the token is set, then saves it', async () => {
    const sent = [];
    const call = vi.fn(async (path, init = {}) => {
      sent.push({ path, method: init.method, body: init.body ? JSON.parse(init.body) : null });
      const bot = { enabled: true, has_token: true, state: 'pending', username: 'new_bot' };
      return json(store(init.method === 'PATCH' ? { bot, domain: 'new.example.com' } : { bot }));
    });
    render(
      <>
        <Editor initial={store()} call={call} toast={() => {}} onClose={() => {}} onDone={() => {}} />
        <DialogHost />
      </>,
    );
    const domain = screen.getByDisplayValue('old.example.com');
    await userEvent.clear(domain);
    await userEvent.type(domain, 'new.example.com');
    await userEvent.type(screen.getByPlaceholderText('123456789:AA…'), '123456789:abcdefghij');
    await userEvent.click(screen.getByRole('button', { name: 'ثبت و اتصال' }));
    await waitFor(() => expect(screen.getByRole('button', { name: 'جایگزین' })).toBeInTheDocument());
    expect(screen.getByDisplayValue('new.example.com')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: /ذخیرهٔ تغییرات/ }));
    await userEvent.click(await screen.findByRole('button', { name: 'تغییر دامنه' }));
    await waitFor(() => expect(sent.at(-1).method).toBe('PATCH'));
    expect(sent.at(-1).body).toEqual({ domain: 'new.example.com' });
  });
});

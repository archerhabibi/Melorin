import { describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

// The profile tab pulls in the loyalty club, the referral card and the Google flow; none of them matter here.
vi.mock('../src/Loyalty.tsx', () => ({ default: () => null }));
vi.mock('../src/Referral.tsx', () => ({ default: () => null }));
vi.mock('../src/GoogleLinkFlow.tsx', () => ({ default: () => null }));

import { Profile } from '../src/Dashboard.tsx';

const res = (body, status = 200) => new Response(JSON.stringify(body), { status });
const account = { id: 'u1', display_name: 'Sara', identities: [], totp_enabled: false };

function mount(method, onPassword = () => res({ ok: true })) {
  const calls = [];
  const coreFetch = async (path, o = {}) => {
    const body = o.body ? JSON.parse(o.body) : undefined;
    calls.push([o.method || 'GET', path, body]);
    if (path === '/api/v1/identity/reauth') return res({ method });
    if (path === '/api/v1/identity/reauth/email/start') return res({ ok: true, expires_in: 600 });
    if (path === '/api/v1/me/password') return onPassword(body);
    return res({});
  };
  const notify = vi.fn();
  render(
    <Profile
      coreFetch={coreFetch}
      storeId="s1"
      account={account}
      notify={notify}
      reload={() => {}}
      onGoogleRelogin={() => {}}
    />,
  );
  return { calls, notify };
}

describe('changing the password needs proof of who is asking (R-13)', () => {
  it('an account with a password sends its current password with the new one', async () => {
    const { calls } = mount('password');
    const current = await screen.findByPlaceholderText('رمز فعلی');
    const next = screen.getByPlaceholderText('رمز عبور جدید');
    const submit = screen.getByRole('button', { name: 'تغییر رمز' });
    await userEvent.type(next, 'a-brand-new-password-1');
    expect(submit).toBeDisabled(); // the new password alone is not enough
    await userEvent.type(current, 'the-old-password-1');
    expect(submit).toBeEnabled();
    await userEvent.click(submit);
    await waitFor(() => expect(calls.find(([, p]) => p === '/api/v1/me/password')).toBeTruthy());
    expect(calls.find(([, p]) => p === '/api/v1/me/password')[2]).toEqual({
      password: 'a-brand-new-password-1',
      current_password: 'the-old-password-1',
    });
  });

  it('an account with no password yet asks for an e-mailed code and sends it as reauth_code', async () => {
    const { calls } = mount('email_code');
    const code = await screen.findByPlaceholderText('کد ایمیل');
    await userEvent.click(screen.getByRole('button', { name: 'ارسال کد' }));
    await waitFor(() =>
      expect(calls.some(([m, p]) => m === 'POST' && p === '/api/v1/identity/reauth/email/start')).toBe(true),
    );
    await userEvent.type(code, '123456');
    await userEvent.type(screen.getByPlaceholderText('رمز عبور جدید'), 'a-brand-new-password-1');
    await userEvent.click(screen.getByRole('button', { name: 'تنظیم رمز' }));
    await waitFor(() => expect(calls.find(([, p]) => p === '/api/v1/me/password')).toBeTruthy());
    expect(calls.find(([, p]) => p === '/api/v1/me/password')[2]).toEqual({
      password: 'a-brand-new-password-1',
      reauth_code: '123456',
    });
  });

  it('shows the server message when the proof is refused and keeps what was typed', async () => {
    const { notify } = mount('password', () =>
      res({ error: { code: 'REAUTH_REQUIRED', message: 'برای این تغییر رمز فعلی لازم است.' } }, 401),
    );
    await userEvent.type(await screen.findByPlaceholderText('رمز فعلی'), 'wrong-old-password');
    await userEvent.type(screen.getByPlaceholderText('رمز عبور جدید'), 'a-brand-new-password-1');
    await userEvent.click(screen.getByRole('button', { name: 'تغییر رمز' }));
    await waitFor(() => expect(notify).toHaveBeenCalledWith('برای این تغییر رمز فعلی لازم است.'));
    expect(screen.getByPlaceholderText('رمز عبور جدید')).toHaveValue('a-brand-new-password-1');
  });
});

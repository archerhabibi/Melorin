// Reseller settings: the bot texts are edited over what is stored, and never saved before they were read.
import { describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Branding } from '../src/reseller/ResellerSettings.tsx';

const res = (body, status = 200) => new Response(JSON.stringify(body), { status });
const STORE = { branding: { title: 'Shop' }, bot_messages: { welcome: 'hi', rules: 'no spam' } };

function stub(loads = [() => res(STORE)]) {
  const patches = [];
  const coreFetch = vi.fn(async (path, init = {}) => {
    if (init.method === 'PATCH') {
      patches.push(JSON.parse(init.body));
      return res({ ok: true });
    }
    return (loads.length > 1 ? loads.shift() : loads[0])();
  });
  return { coreFetch, patches };
}

const show = (coreFetch) =>
  render(<Branding coreFetch={coreFetch} base="/api/v1/stores/s1/reseller" storeId="s1" notify={vi.fn()} />);
const field = (name) => screen.getByRole('textbox', { name });
const save = () => screen.getByRole('button', { name: 'ذخیره' });

describe('reseller bot texts', () => {
  it('shows the stored texts and sends only the edited one', async () => {
    const { coreFetch, patches } = stub();
    show(coreFetch);
    await waitFor(() => expect(field('متن خوشامد')).toHaveValue('hi'));
    expect(field('قوانین فروشگاه')).toHaveValue('no spam');
    await userEvent.clear(field('متن خوشامد'));
    await userEvent.type(field('متن خوشامد'), 'hello');
    await userEvent.click(save());
    await waitFor(() => expect(patches).toHaveLength(1));
    expect(patches[0].bot_messages).toEqual({ welcome: 'hello' });
  });

  it('sends an emptied text as empty, and no texts when none changed', async () => {
    const { coreFetch, patches } = stub();
    show(coreFetch);
    await waitFor(() => expect(save()).toBeEnabled());
    await userEvent.click(save());
    await userEvent.clear(field('قوانین فروشگاه'));
    await userEvent.click(save());
    await waitFor(() => expect(patches).toHaveLength(2));
    expect(patches[0]).not.toHaveProperty('bot_messages');
    expect(patches[1].bot_messages).toEqual({ rules: '' });
  });

  it('saves nothing until the current settings were read', async () => {
    const { coreFetch, patches } = stub([() => res({}, 500), () => res(STORE)]);
    show(coreFetch);
    await screen.findByRole('alert');
    expect(save()).toBeDisabled();
    await userEvent.click(screen.getByRole('button', { name: 'تلاش دوباره' }));
    await waitFor(() => expect(save()).toBeEnabled());
    expect(field('متن خوشامد')).toHaveValue('hi');
    expect(patches).toHaveLength(0);
  });
});

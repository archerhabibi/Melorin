import { useState } from 'react';
import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Chips } from '../src/features/panels/panelUi.tsx';
import { PasarguardScope } from '../src/features/panels/GroupPicker.tsx';

// Manual id entry is the fallback when the panel cannot be read, so nothing checks the ids it produces:
// it must never turn what the admin typed or pasted into a different number.
function renderChips(start = []) {
  const seen = { ids: start };
  function Harness() {
    const [ids, setIds] = useState(start);
    seen.ids = ids;
    return <Chips values={ids} onChange={setIds} placeholder="id" />;
  }
  render(<Harness />);
  return seen;
}

describe('manual PasarGuard id entry', () => {
  it('takes the Persian and Arabic digits of an Iranian keyboard', async () => {
    const user = userEvent.setup();
    const seen = renderChips();
    await user.type(screen.getByRole('textbox'), '۱۲{Enter}٣{Enter}');
    expect(seen.ids).toEqual([12, 3]);
  });

  it('keeps a pasted list as separate ids instead of gluing it into one', async () => {
    const user = userEvent.setup();
    const seen = renderChips([2]);
    await user.click(screen.getByRole('textbox'));
    await user.paste('#1, 2، 3\n۴۵');
    await user.keyboard('{Enter}');
    expect(seen.ids).toEqual([2, 1, 3, 45]);
  });

  it('closes a chip on a Latin or Persian comma and on leaving the field', async () => {
    const user = userEvent.setup();
    const seen = renderChips();
    await user.type(screen.getByRole('textbox'), '4,5،6');
    await user.tab();
    expect(seen.ids).toEqual([4, 5, 6]);
  });

  it('takes Persian digits for the user template id too', async () => {
    const user = userEvent.setup();
    const seen = { tpl: '' };
    function Harness() {
      const [tpl, setTpl] = useState('');
      seen.tpl = tpl;
      const f = { url: '', verifyTls: true, auth: 'token', token: '', scope: 'template', groups: [], tpl };
      return <PasarguardScope f={f} withCreds set={(k) => (k === 'tpl' ? setTpl : () => {})} />;
    }
    render(<Harness />);
    await user.click(screen.getByRole('button', { name: /ورود دستی شناسه/ }));
    await user.type(screen.getByRole('textbox', { name: 'شناسه قالب کاربر' }), '۷');
    expect(seen.tpl).toBe('7');
  });
});

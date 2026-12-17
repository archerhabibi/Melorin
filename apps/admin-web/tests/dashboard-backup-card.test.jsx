// The dashboard card «آخرین Backup»: newest run, and a warning when no usable backup is recent.
import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import Dashboard from '../src/features/dashboard/Dashboard.tsx';

const hoursAgo = (h) => new Date(Date.now() - h * 3_600_000).toISOString();
const run = (status, h) => ({ id: `${status}-${h}`, status, created_at: hoursAgo(h) });
const card = () => screen.getByText('آخرین Backup').closest('section');

describe('dashboard backup card', () => {
  it('is quiet when a good backup is recent', () => {
    render(<Dashboard api={{ backups: [run('succeeded', 3), run('succeeded', 27)] }} toast={() => {}} />);
    expect(card().textContent).toContain('موفق');
    expect(card().textContent).not.toContain('نسخهٔ سالم');
  });

  it('warns when the newest runs failed and the last good backup is old', () => {
    render(<Dashboard api={{ backups: [run('failed', 1), run('succeeded', 70)] }} toast={() => {}} />);
    expect(card().textContent).toContain('ناموفق');
    expect(card().textContent).toMatch(/آخرین نسخهٔ سالم .* گرفته شده است/);
  });

  it('counts a partial run (local copy complete) as a good one', () => {
    render(<Dashboard api={{ backups: [run('partial', 2)] }} toast={() => {}} />);
    expect(card().textContent).not.toContain('نسخهٔ سالم');
  });

  it('says so when nothing usable was ever made', () => {
    render(<Dashboard api={{ backups: [run('failed', 1), run('queued', 0)] }} toast={() => {}} />);
    expect(card().textContent).toContain('هنوز نسخهٔ سالمی ساخته نشده است.');
  });

  it('keeps the empty state', () => {
    render(<Dashboard api={{ backups: [] }} toast={() => {}} />);
    expect(card().textContent).toContain('هنوز Backup ثبت نشده');
  });
});

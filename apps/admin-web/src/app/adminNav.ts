import type { LucideIcon } from 'lucide-react';
import {
  Activity,
  BarChart3,
  CreditCard,
  Fingerprint,
  LayoutDashboard,
  Package,
  Paintbrush,
  PanelTop,
  Percent,
  Server,
  Settings,
  ShieldCheck,
  Ticket,
  Users,
  Boxes,
  ScrollText,
  Store,
  Layers,
  UserRound,
  BellRing,
  Megaphone,
  UserCheck,
  DatabaseBackup,
  UserPlus,
  Gift,
  Award,
  UsersRound,
  Zap,
} from 'lucide-react';

// Section keys are Persian labels (AdminSections/AdminExtra route on them); slug drives the URL hash.
export const groups: [string, [string, LucideIcon, string][], string?][] = [
  [
    'نمای کلی',
    [
      ['داشبورد', LayoutDashboard, 'home'],
      ['گزارشات و نمودارها', BarChart3, 'reports'],
    ],
  ],
  [
    'فروش و عملیات',
    [
      ['سفارش‌ها', Package, 'orders'],
      ['پرداخت‌ها', CreditCard, 'payments'],
      ['اکانت‌های VPN', Server, 'vpn'],
    ],
  ],
  [
    'مشتریان',
    [
      ['کاربران', Users, 'users'],
      ['هویت', Fingerprint, 'identity'], // customer identity review / auto-link / trusted devices
    ],
  ],
  [
    'فروشگاه‌ها و نمایندگان',
    [
      ['فروشگاه‌ها', Store, 'stores'], // the store hub: profile, panel access, volume, prices, API, notices, bots
      ['درخواست‌های نمایندگی', UserPlus, 'reseller-applications'], // + tab «اقدامات تکمیلی» (former «کارهای دستی»)
    ],
  ],
  [
    'کاتالوگ و بازاریابی',
    [
      ['بسته‌های فروش', Layers, 'bundles'],
      ['محصولات VPN', Boxes, 'products'],
      ['کوپن‌ها', Percent, 'coupons'],
      ['برنامه‌های معرفی', Gift, 'referral-programs'],
      ['باشگاه مشتریان', Award, 'loyalty-club'],
    ],
    'مسیر فروش: پنل و مقصد ← بسته فروش ← پکیج',
  ],
  [
    'زیرساخت و عملیات پنل',
    [
      ['پنل‌ها و مقصدهای فروش', PanelTop, 'panels'],
      ['پایش و سلامت', ShieldCheck, 'infra-health'],
      ['عملیات مدیریتی', Activity, 'panel-ops'], // tabs: عملیات پنل / عملیات گروهی (bulk runs: previews + resumable, infrastructure permission)
    ],
  ],
  [
    'اعلان‌ها، ارتباطات و پشتیبانی',
    [
      ['پیام همگانی', Megaphone, 'broadcasts'],
      ['مرکز رویداد', BellRing, 'event-center'],
      ['تیکت‌ها', Ticket, 'tickets'], // UI grouping only: tickets stay their own backend module
    ],
  ],
  [
    'سیستم و امنیت',
    [
      ['تنظیمات', Settings, 'settings'],
      ['دکمه‌های تلگرام', Paintbrush, 'button-styles'], // «system» permission (owner), so it lives with the owner-only settings
      ['عضویت اجباری کانال', UserCheck, 'channel-join'], // «system» permission, like the Telegram buttons
      ['پشتیبان‌گیری', DatabaseBackup, 'backups'], // «system» permission (owner): backups, schedule, download; restore is a CLI command
      ['ممیزی', ScrollText, 'audit'],
      ['تیم مدیریت', UsersRound, 'admin-team'],
      ['حساب من', UserRound, 'my-account'],
    ],
  ],
];
export const flat = groups.flatMap(([, items]) => items);
// The hash may carry deep-link params (#/panels?id=<id>); only the path picks the section. No legacy aliases: Melorin has never been released.
/** The Help Center is not a menu entry (every role may read it); it is reached from the header, the menu foot and F1. */
export const HELP_SECTION = 'مرکز راهنما';
export const fromHash = () => {
  const path = window.location.hash.split('?')[0];
  if (path === '#/help') return HELP_SECTION;
  return (flat.find((x) => `#/${x[2]}` === path) || flat[0])[0];
};

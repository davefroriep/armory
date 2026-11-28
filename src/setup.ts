import { App } from '@capacitor/app';
import { calendar } from './intervals/calendar';
import { isNative } from './native/service';
import { updateSettings } from './store/settings';

function handleDeepLink(url: string): void {
  try {
    const u = new URL(url.replace(/^armory:\/\//, 'https://armory.invalid/'));
    const host = u.hostname.toLowerCase();
    const path = u.pathname.replace(/\//g, '').toLowerCase();
    if (host === 'setup' || path === 'setup') {
      applySetup(u.searchParams.get('key') ?? '', u.searchParams.get('aid'));
      return;
    }
    if (host === 'open' || path === 'open') {
      const route = u.searchParams.get('route');
      const date = u.searchParams.get('date');
      if (route === 'review') {
        location.hash = '#/review';
      } else if (date && /^\d{4}-\d{2}-\d{2}$/.test(date)) {
        location.hash = `#/?date=${date}`;
        window.dispatchEvent(new CustomEvent('armory:select-date', { detail: { ymd: date } }));
      } else {
        location.hash = '#/';
      }
    }
  } catch { /* ignore */ }
}

/**
 * One-time Intervals.icu hookup without ever putting the key in the repo.
 *   PWA:      https://davefroriep.github.io/armory/#setup=<key>[&aid=<athleteId>]
 *   Android:  armory://setup?key=<key>[&aid=<athleteId>]
 *   Widget:   armory://open?date=YYYY-MM-DD | armory://open?route=review
 * The key is stored in this device's localStorage and the URL fragment is stripped immediately
 * (fragments are never sent to the server).
 */
export function applySetup(key: string, aid?: string | null): boolean {
  const k = key.trim();
  if (!/^[A-Za-z0-9]{16,64}$/.test(k)) return false;
  updateSettings({ apiKey: k, ...(aid && /^i?\d+$/.test(aid) ? { athleteId: aid.startsWith('i') ? aid : `i${aid}` } : {}) });
  void calendar.refresh();
  toast('Intervals.icu connected ✓');
  return true;
}

function toast(msg: string): void {
  const t = document.createElement('div');
  t.className = 'toast';
  t.textContent = msg;
  document.body.appendChild(t);
  setTimeout(() => t.remove(), 3200);
}

export function initSetupLinks(): void {
  // Web: #setup=<key>
  const m = location.hash.match(/[#&]setup=([^&]+)/);
  if (m) {
    const aid = location.hash.match(/[#&]aid=([^&]+)/)?.[1];
    applySetup(decodeURIComponent(m[1]), aid);
    history.replaceState(null, '', location.pathname + location.search + '#/');
  }
  // Android: armory://setup?... or armory://open?...
  if (isNative()) {
    void App.getLaunchUrl().then((res) => {
      if (res?.url) handleDeepLink(res.url);
    }).catch(() => {});
    void App.addListener('appUrlOpen', ({ url }) => {
      handleDeepLink(url);
    });
  }
}

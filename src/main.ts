import './style.css';
import { App } from '@capacitor/app';
import { retryPending } from './workout/sync';
import { homeScreen } from './ui/home';
import { toast } from './ui/lifts/kit';
import { gymCam } from './lifts/gymCam';
import { shareJobs } from './lifts/shareJobs';
import { initRemoteCommands } from './lifts/remote';
import { voice } from './lifts/voice';
import { initWallboardSync, wallboard } from './wallboard/sync';
import { initSetupLinks } from './setup';
import { calendar } from './intervals/calendar';
import { forceCloseApp, isNative } from './native/service';
import { appUpdater } from './native/appUpdater';
import { ensureDailyBackup, initAutoBackup } from './store/backup';
import { onAppForegroundResume, releaseBike } from './ble/sources';
import { workoutKeepAlive } from './workout/keepAlive';
import { consumeBackInterceptor, parentHash } from './nav';
import { syncModalInert, wireModalBackdrop } from './ui/dom';

type Screen = (root: HTMLElement, args: string[], query: URLSearchParams) => (() => void) | void;

function lazyScreen(load: () => Promise<Screen>): Screen {
  return (r, a, q) => {
    let dead = false;
    let innerCleanup: (() => void) | void;
    void load().then((fn) => {
      if (dead) return;
      innerCleanup = fn(r, a, q);
    });
    return () => {
      dead = true;
      innerCleanup?.();
    };
  };
}

const lazyCardio = (eq: 'airbike' | 'spin' | 'treadmill'): Screen => (r, a, q) =>
  lazyScreen(
    a[0] === 'p'
      ? () => import('./ui/hud').then((m): Screen => (rt, ar, qu) => m.hudScreen(rt, ar.slice(1), qu))
      : a[0] === 'w'
        ? () => import('./ui/cardioWorkout').then((m): Screen => (rt, ar) => m.cardioWorkoutScreen(rt, ar.slice(1)))
        : a[0] === 'history'
          ? () => import('./ui/cardioAnalytics').then((m): Screen => (rt) => m.cardioHistoryScreen(rt, eq))
          : a[0] === 'progress'
            ? () => import('./ui/cardioAnalytics').then((m): Screen => (rt) => m.cardioProgressScreen(rt, eq))
            : () => import('./ui/equipment').then((m): Screen => (rt) => (
                eq === 'airbike' ? m.airbikeScreen(rt) : eq === 'spin' ? m.spinScreen(rt) : m.treadmillScreen(rt)
              )),
  )(r, a, q);

const routes: Record<string, Screen> = {
  '': homeScreen,
  program: lazyScreen(() => import('./ui/program').then((m) => m.programScreen)),
  calendar: lazyScreen(() => import('./ui/calendar').then((m) => m.calendarScreen)),
  review: lazyScreen(() => import('./ui/review').then((m) => m.reviewScreen)),
  airbike: lazyCardio('airbike'),
  spin: lazyCardio('spin'),
  treadmill: lazyCardio('treadmill'),
  strength: lazyScreen(() => import('./ui/lifts').then((m) => m.liftsScreen)),
  settings: lazyScreen(() => import('./ui/settings').then((m) => m.settingsScreen)),
  wallboard: lazyScreen(() => import('./ui/wallboardPreview').then((m) => m.wallboardPreviewScreen)),
};

const root = document.getElementById('app')!;
let cleanup: (() => void) | void;
let routeKey = '';

export type LeaveGuard = (targetHash: string) => Promise<boolean>;
let leaveGuard: LeaveGuard | null = null;
let bypassGuard = false;
let guardBusy = false;

/** Register an async confirmation guard before leaving the active route (e.g. running workout). */
export function setLeaveGuard(fn: LeaveGuard | null): void {
  leaveGuard = fn;
}

/** Allow the next programmatic hash navigation to bypass the active leave guard. */
export function allowNextRoute(): void {
  bypassGuard = true;
}

function route(): void {
  const raw = location.hash.replace(/^#\/?/, '');
  const [path, qs = ''] = raw.split('?');
  const [name = '', ...args] = path.split('/').filter(Boolean);
  const key = path;
  if (key === routeKey && cleanup) {
    if (name === '' && qs) {
      const qDate = new URLSearchParams(qs).get('date');
      if (qDate && /^\d{4}-\d{2}-\d{2}$/.test(qDate)) {
        window.dispatchEvent(new CustomEvent('armory:select-date', { detail: { ymd: qDate } }));
      }
    }
    return;
  }
  if (bypassGuard) {
    bypassGuard = false;
  } else if (leaveGuard && routeKey) {
    const restoreHash = `#/${routeKey}`;
    const targetHash = `#/${raw}`;
    history.pushState(null, '', restoreHash);
    if (!guardBusy) {
      guardBusy = true;
      void leaveGuard(targetHash).then((allow) => {
        guardBusy = false;
        if (allow) {
          leaveGuard = null;
          bypassGuard = true;
          location.hash = targetHash;
        }
      });
    }
    return;
  }
  leaveGuard = null;
  routeKey = key;
  cleanup?.();
  document.querySelectorAll<HTMLElement>('.lmodal, [data-exit-sheet]').forEach((m) => m.dispatchEvent(new CustomEvent('armory:dismiss')));
  syncModalInert();
  // The machine link lives across every AirBike / Spin / Treadmill / Ruck screen; leaving all drops it.
  if (name !== 'airbike' && name !== 'spin' && name !== 'treadmill' && !(name === 'strength' && args[0] === 'hr')) releaseBike();
  root.className = '';
  const screenHost = document.createElement('div');
  screenHost.className = 'screen';
  root.replaceChildren(screenHost);
  window.scrollTo(0, 0);
  cleanup = (routes[name] ?? routes[''])(screenHost, args, new URLSearchParams(qs));
}

function promptExit(): void {
  if (document.querySelector('.modal[data-exit-sheet]')) return;
  const el = document.createElement('div');
  el.className = 'modal';
  el.dataset.exitSheet = '1';
  el.innerHTML = `<div class="sheet" role="dialog" aria-modal="true">
    <h2>Exit Armory Fit?</h2>
    <p>Are you sure you want to exit?</p>
    <button class="btn primary big" type="button" data-exit="0">No</button>
    <button class="btn danger big" type="button" data-exit="1">Yes</button>
  </div>`;
  let closed = false;
  let offBackdrop = () => {};
  const close = (): void => {
    if (closed) return;
    closed = true;
    offBackdrop();
    el.remove();
    syncModalInert();
  };
  offBackdrop = wireModalBackdrop(el, close);
  el.addEventListener('click', (e) => {
    const b = (e.target as HTMLElement).closest<HTMLElement>('[data-exit]');
    if (!b) return;
    close();
    if (b.dataset.exit === '1') void forceCloseApp().catch(() => App.exitApp());
  });
  document.body.appendChild(el);
  syncModalInert();
}

initSetupLinks();
initAutoBackup();
appUpdater.init();
voice.init();
initRemoteCommands();
voice.toasted.on(({ msg, kind }) => toast(msg, kind ? { kind } : {}));
initWallboardSync();

// Single debounced foreground-resume handler (250ms coalesce) so visibilitychange + appStateChange never double-fire.
let resumeCoalesceTimer: ReturnType<typeof setTimeout> | null = null;
let resumeNeedsNativeWork = false;
function handleForegroundResume(fromNativeAppState: boolean): void {
  if (fromNativeAppState) resumeNeedsNativeWork = true;
  if (resumeCoalesceTimer) return;
  resumeCoalesceTimer = setTimeout(() => {
    resumeCoalesceTimer = null;
    const doNative = resumeNeedsNativeWork || isNative();
    resumeNeedsNativeWork = false;
    void onAppForegroundResume();
    workoutKeepAlive.onForegroundResume();
    void gymCam.probe(1800);
    void import('./store/coachPatch').then((m) => m.syncCoachPatches({ silent: true })).catch(() => {});
    shareJobs.onForegroundResume();
    if (doNative) {
      calendar.checkDayRollover(true);
      ensureDailyBackup();
      void appUpdater.onAppResume();
      wallboard.pushNow();
      void import('./native/widgetSync').then((m) => m.pushWidgetCalendarNow()).catch(() => {});
    }
  }, 250);
}

// Coming back to the app (or the phone waking up) retries a stalled sensor link immediately.
document.addEventListener('visibilitychange', () => {
  if (!document.hidden) handleForegroundResume(false);
});
window.addEventListener('hashchange', route);
if (isNative()) {
  void App.addListener('appStateChange', ({ isActive }) => {
    if (isActive) handleForegroundResume(true);
  });
  void App.addListener('backButton', () => {
    const modals = document.querySelectorAll<HTMLElement>('.lmodal:not([hidden]), .modal:not([hidden])');
    const topModal = modals[modals.length - 1];
    if (topModal) {
      topModal.dispatchEvent(new CustomEvent('armory:dismiss'));
      return;
    }
    if (consumeBackInterceptor()) return;
    const backToday = document.querySelector<HTMLElement>('[data-back-today]');
    if (backToday) {
      backToday.click();
      return;
    }
    const up = parentHash(routeKey);
    if (up === null) {
      promptExit();
      return;
    }
    location.hash = up;
  });
}
route();

// Defer non-critical background startup work off the cold-start render path.
if (isNative()) {
  setTimeout(() => {
    void import('./native/widgetSync').then((m) => m.initWidgetSync()).catch(() => {});
  }, 400);
}
setTimeout(() => {
  void import('./workout/repair').then((m) => {
    void m.repairDec24GallowayLocal();
    void m.repairDec25AirbikeHrLocal();
  }).catch(() => {});
  void import('./store/coachPatch').then((m) => m.syncCoachPatches({ silent: true })).catch(() => {});
}, 1200);
void gymCam.probe(1800).then(() => shareJobs.resumePending());
shareJobs.resumePending();

// Retry any workouts that were saved while offline / before the API key was set.
const retry = () => {
  void gymCam.probe(1800);
  void retryPending().catch(() => {});
};
window.addEventListener('online', retry);
setTimeout(retry, 2500);

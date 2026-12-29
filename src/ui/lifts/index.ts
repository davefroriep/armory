import './lifts.css';
import { mountTopResume, mountTopSharePill } from '../chrome';
import { syncModalInert } from '../dom';

type Build = (host: HTMLElement, args: string[], query: URLSearchParams) => (() => void) | void;

const SUB: Record<string, () => Promise<Build>> = {
  '': () => import('./train').then((m) => (h, _a, q) => m.trainScreen(h, q)),
  history: () => import('./history').then((m) => (h) => m.historyScreen(h)),
  progress: () => import('./progress').then((m) => (h) => m.progressScreen(h)),
  compare: () => import('./compare').then((m) => (h, a, q) => m.compareScreen(h, a, q)),
  exercises: () => import('./exercises').then((m) => (h) => m.exercisesScreen(h)),
  session: () => import('./session').then((m) => (h, a) => m.sessionScreen(h, a)),
  summary: () => import('./summary').then((m) => (h, a) => m.summaryScreen(h, a)),
  workout: () => import('./history').then((m) => (h, a) => m.workoutScreen(h, a)),
  routine: () => import('./routine').then((m) => (h, a) => m.routineScreen(h, a)),
  exercise: () => import('./exercise').then((m) => (h, a) => m.exerciseScreen(h, a)),
  settings: () => import('./settings').then((m) => (h) => m.liftSettingsScreen(h)),
  hr: () => import('../strength').then((m) => (h, _a, q) => m.strengthHrScreen(h, q)),
  'hr/history': () => import('../cardioAnalytics').then((c) => (h) => c.cardioHistoryScreen(h, 'ruck')),
  'hr/progress': () => import('../cardioAnalytics').then((c) => (h) => c.cardioProgressScreen(h, 'ruck')),
  'hr/w': () => import('../cardioWorkout').then((c) => (h, a) => c.cardioWorkoutScreen(h, a.slice(1))),
};

/**
 * #/strength/... : the lift tracker. Each sub-screen gets its own host element, so its event listeners die
 * with it (the shared #app root outlives every route).
 */
export function liftsScreen(root: HTMLElement, args: string[], query: URLSearchParams): () => void {
  const [sub = '', ...rest] = args;
  const host = document.createElement('div');
  host.className = 'lhost';
  root.appendChild(host);
  let dead = false;
  let cleanup: (() => void) | void;
  const key = sub === 'hr' && (rest[0] === 'history' || rest[0] === 'progress' || rest[0] === 'w') ? `hr/${rest[0]}` : sub;
  void (SUB[key] ?? SUB[''])().then((build) => {
    if (dead) return;
    cleanup = build(host, rest, query);
  });
  const offResume = sub !== 'session' && sub !== 'summary' ? mountTopResume(host) : null;
  const offShare = mountTopSharePill(host);
  return () => {
    dead = true;
    offResume?.();
    offShare();
    cleanup?.();
    document.querySelectorAll('.lmodal').forEach((e) => e.dispatchEvent(new CustomEvent('armory:dismiss')));
    document.querySelectorAll('.lmodal, .camera, .ltoast').forEach((e) => e.remove());
    syncModalInert();
    document.body.classList.remove('dock-open');
    host.remove();
  };
}

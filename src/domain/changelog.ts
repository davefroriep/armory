import rawChangelog from '../data/changelog.json';
import { REV } from '../rev';

export interface ChangelogEntry {
  tag: string;
  date: string;
  title: string;
  changes: string[];
}

export const LAST_SEEN_REV_KEY = 'armory.lastSeenRev.v1';

export const CHANGELOG: readonly ChangelogEntry[] = rawChangelog as ChangelogEntry[];

export function normalizeReleaseTag(raw?: string | null): string | null {
  if (!raw) return null;
  const m = raw.trim().match(/v?(\d+)\.(\d+)/);
  if (!m) return null;
  return `v${Number(m[1])}.${Number(m[2])}`;
}

export function compareReleaseTags(a?: string | null, b?: string | null): number {
  const ma = a?.trim().match(/v?(\d+)\.(\d+)/);
  const mb = b?.trim().match(/v?(\d+)\.(\d+)/);
  if (!ma && !mb) return 0;
  if (!ma) return -1;
  if (!mb) return 1;
  const majDiff = Number(ma[1]) - Number(mb[1]);
  if (majDiff !== 0) return majDiff;
  return Number(ma[2]) - Number(mb[2]);
}

export function findChangelogEntry(tag?: string | null): ChangelogEntry | undefined {
  const norm = normalizeReleaseTag(tag);
  if (!norm) return undefined;
  return CHANGELOG.find((e) => normalizeReleaseTag(e.tag) === norm);
}

/**
 * Returns the release entries that are "new" for a given target tag (and optional prior tag).
 * If `fromTag` is older than `toTag`, returns every release strictly newer than `fromTag` up through `toTag`.
 * Otherwise returns the entry matching `toTag`, falling back to the latest entry in `CHANGELOG`.
 */
export function selectWhatsNewEntries(opts: { tag?: string | null; fromTag?: string | null } = {}): {
  highlighted: ChangelogEntry[];
  older: ChangelogEntry[];
  targetTag: string;
  fromTag: string | null;
} {
  const targetTag = normalizeReleaseTag(opts.tag) ?? normalizeReleaseTag(REV) ?? CHANGELOG[0]?.tag ?? REV;
  const fromTagNorm = normalizeReleaseTag(opts.fromTag);
  const hasUpgradeSpan = !!fromTagNorm && compareReleaseTags(targetTag, fromTagNorm) > 0;

  let highlighted: ChangelogEntry[] = [];
  if (hasUpgradeSpan && fromTagNorm) {
    highlighted = CHANGELOG.filter(
      (e) => compareReleaseTags(e.tag, fromTagNorm) > 0 && compareReleaseTags(e.tag, targetTag) <= 0,
    );
  }
  if (highlighted.length === 0) {
    const exact = findChangelogEntry(targetTag);
    if (exact) highlighted = [exact];
    else if (CHANGELOG.length > 0) highlighted = [CHANGELOG[0]];
  }

  const hiSet = new Set(highlighted.map((e) => normalizeReleaseTag(e.tag)));
  const older = CHANGELOG.filter((e) => !hiSet.has(normalizeReleaseTag(e.tag)));
  return {
    highlighted,
    older,
    targetTag,
    fromTag: hasUpgradeSpan ? fromTagNorm : null,
  };
}

/**
 * Detects an app version upgrade across boots (covers both auto-updater and manual APK/ADB installs).
 * On first-ever boot with no stored version, silently records `currentTag` and returns null.
 */
export function detectAndRecordAppUpgrade(
  currentTag: string = REV,
  storage: Pick<Storage, 'getItem' | 'setItem'> | null = typeof localStorage !== 'undefined' ? localStorage : null,
): { fromTag: string; toTag: string } | null {
  const cur = normalizeReleaseTag(currentTag);
  if (!cur || !storage) return null;
  let prevRaw: string | null = null;
  try {
    prevRaw = storage.getItem(LAST_SEEN_REV_KEY);
  } catch {
    return null;
  }
  const prev = normalizeReleaseTag(prevRaw);
  try {
    if (!prev || compareReleaseTags(cur, prev) !== 0) {
      storage.setItem(LAST_SEEN_REV_KEY, cur);
    }
  } catch {
    /* ignore quota/private-mode errors */
  }
  if (prev && compareReleaseTags(cur, prev) > 0) {
    return { fromTag: prev, toTag: cur };
  }
  return null;
}

import fs from 'node:fs';
import path from 'node:path';
import { describe, expect, it } from 'vitest';
import {
  CHANGELOG,
  LAST_SEEN_REV_KEY,
  compareReleaseTags,
  detectAndRecordAppUpgrade,
  findChangelogEntry,
  normalizeReleaseTag,
  selectWhatsNewEntries,
} from '../src/domain/changelog';
import { REV } from '../src/rev';

describe('Release Changelog & What\'s New', () => {
  it('validates changelog.json integrity, descending order, and guarantees an entry for current REV', () => {
    expect(CHANGELOG.length).toBeGreaterThan(0);

    const seen = new Set<string>();
    for (let i = 0; i < CHANGELOG.length; i++) {
      const e = CHANGELOG[i];
      const norm = normalizeReleaseTag(e.tag);
      expect(norm).toBe(e.tag);
      expect(seen.has(e.tag)).toBe(false);
      seen.add(e.tag);
      expect(e.date).toMatch(/^\d{4}-\d{2}-\d{2}$/);
      expect(e.title.trim().length).toBeGreaterThan(3);
      expect(Array.isArray(e.changes)).toBe(true);
      expect(e.changes.length).toBeGreaterThan(0);
      for (const c of e.changes) {
        expect(c.trim().length).toBeGreaterThan(5);
      }
      if (i > 0) {
        expect(compareReleaseTags(CHANGELOG[i - 1].tag, e.tag)).toBeGreaterThan(0);
      }
    }

    // Current build REV must always have a matching release notes entry before publishing.
    const cur = findChangelogEntry(REV);
    expect(cur, `Missing changelog entry for ${REV} in src/data/changelog.json`).toBeDefined();
    expect(cur!.changes.length).toBeGreaterThan(0);
  });

  it('selects single-release notes or multi-build catch-up ranges cleanly', () => {
    const single = selectWhatsNewEntries({ tag: 'v0.245' });
    expect(single.targetTag).toBe('v0.245');
    expect(single.fromTag).toBeNull();
    expect(single.highlighted.map((e) => e.tag)).toEqual(['v0.245']);
    expect(single.older.some((e) => e.tag === 'v0.245')).toBe(false);

    const multi = selectWhatsNewEntries({ tag: 'v0.246', fromTag: 'v0.243' });
    expect(multi.targetTag).toBe('v0.246');
    expect(multi.fromTag).toBe('v0.243');
    expect(multi.highlighted.map((e) => e.tag)).toEqual(['v0.246', 'v0.245', 'v0.244']);
    expect(multi.older.some((e) => e.tag === 'v0.243')).toBe(true);
    expect(multi.older.some((e) => e.tag === 'v0.245')).toBe(false);

    // Unknown future tag falls back cleanly to latest bundled entry
    const fallback = selectWhatsNewEntries({ tag: 'v9.999' });
    expect(fallback.highlighted.length).toBe(1);
    expect(fallback.highlighted[0].tag).toBe(CHANGELOG[0].tag);
  });

  it('detects version upgrades across boots without spamming fresh installs or same-version boots', () => {
    const mem = new Map<string, string>();
    const storage = {
      getItem: (k: string) => mem.get(k) ?? null,
      setItem: (k: string, v: string) => { mem.set(k, v); },
    };

    // First-ever install records current version silently
    expect(detectAndRecordAppUpgrade('v0.245', storage)).toBeNull();
    expect(mem.get(LAST_SEEN_REV_KEY)).toBe('v0.245');

    // Same version reboot returns null
    expect(detectAndRecordAppUpgrade('v0.245', storage)).toBeNull();

    // Upgrading to v0.246 detects v0.245 -> v0.246 and advances marker
    expect(detectAndRecordAppUpgrade('v0.246', storage)).toEqual({ fromTag: 'v0.245', toTag: 'v0.246' });
    expect(mem.get(LAST_SEEN_REV_KEY)).toBe('v0.246');

    // Next boot on v0.246 is quiet
    expect(detectAndRecordAppUpgrade('v0.246', storage)).toBeNull();

    // Downgrade does not trigger an upgrade banner
    expect(detectAndRecordAppUpgrade('v0.244', storage)).toBeNull();
  });

  it('keeps rev.json, src/rev.ts, build.gradle in sync and forbids hardcoded current rev in strength_ui.md', () => {
    const root = path.resolve(__dirname, '..');
    const revJson = JSON.parse(fs.readFileSync(path.join(root, 'rev.json'), 'utf8')) as {
      major: number;
      build: number;
    };
    expect(REV).toBe(`v${revJson.major}.${revJson.build}`);

    const gradle = fs.readFileSync(path.join(root, 'android', 'app', 'build.gradle'), 'utf8');
    const vc = gradle.match(/versionCode\s+(\d+)/);
    expect(vc?.[1]).toBe(String(revJson.build));

    const strengthCard = fs.readFileSync(path.join(root, 'docs', 'context', 'strength_ui.md'), 'utf8');
    const phoneLine = strengthCard.split(/\r?\n/).find((l) => l.includes('**Phone App:**')) ?? '';
    expect(phoneLine).toContain('rev.json');
    expect(phoneLine).not.toMatch(/`v\d+\.\d+`/);
  });
});

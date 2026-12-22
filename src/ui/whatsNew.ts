import { selectWhatsNewEntries, type ChangelogEntry } from '../domain/changelog';
import { REV } from '../rev';
import { esc } from './dom';
import { openSheet, type Sheet } from './lifts/kit';

let activeSheet: Sheet | null = null;

function renderReleaseBlock(entry: ChangelogEntry, isLatest: boolean): string {
  const items = entry.changes.map((c) => `<li>${esc(c)}</li>`).join('');
  return `<article class="wn-rel${isLatest ? ' latest' : ''}">
    <div class="wn-rel-h">
      <span class="wn-tag">${esc(entry.tag)}</span>
      <span class="wn-date">${esc(entry.date)}</span>
      ${isLatest ? '<span class="wn-badge">NEW</span>' : ''}
    </div>
    <h4 class="wn-rel-t">${esc(entry.title)}</h4>
    <ul class="wn-list">${items}</ul>
  </article>`;
}

/** Opens the in-app "What's New" changelog bottom sheet. Works offline from bundled release notes. */
export function openWhatsNewSheet(opts: { tag?: string | null; fromTag?: string | null } = {}): Sheet | null {
  if (typeof document === 'undefined') return null;
  if (activeSheet) {
    activeSheet.close();
    activeSheet = null;
  }

  const { highlighted, older, targetTag, fromTag } = selectWhatsNewEntries({
    tag: opts.tag ?? REV,
    fromTag: opts.fromTag ?? null,
  });

  const spanPill = fromTag && highlighted.length > 1
    ? `${fromTag} → ${targetTag}`
    : targetTag;

  const hiHtml = highlighted.length
    ? highlighted.map((e, idx) => renderReleaseBlock(e, idx === 0 || !!fromTag)).join('')
    : `<div class="wn-empty">Updated to <b>${esc(targetTag)}</b>. No detailed notes recorded for this build yet.</div>`;

  const olderHtml = older.length
    ? `<details class="wn-older">
        <summary>Earlier releases (${older.length})</summary>
        <div class="wn-older-body">${older.map((e) => renderReleaseBlock(e, false)).join('')}</div>
      </details>`
    : '';

  const sh = openSheet(
    `<div class="wn-head">
      <div>
        <h3 class="sh-title">What’s New</h3>
        <div class="wn-sub">Armory Fit <span class="wn-pill">${esc(spanPill)}</span></div>
      </div>
      <button class="wn-x" type="button" data-wn-close aria-label="Close What's New">×</button>
    </div>
    <div class="wn-scroll">
      ${hiHtml}
      ${olderHtml}
    </div>
    <button class="btn primary big" type="button" data-wn-close>Got it</button>`,
    {
      onClose: () => {
        if (activeSheet === sh) activeSheet = null;
      },
    },
  );
  sh.body.classList.add('wn-sheet');
  sh.body.addEventListener('click', (e) => {
    if ((e.target as HTMLElement).closest('[data-wn-close]')) sh.close();
  });
  activeSheet = sh;
  return sh;
}

// Tiny DOM helpers + a history-aware sheet stack (Android Back / browser Back closes the top sheet).

type Child = Node | string | number | null | undefined | false;
type Attrs = Record<string, string | number | boolean | null | undefined | EventListener>;

export function h<K extends keyof HTMLElementTagNameMap>(tag: K, attrs?: Attrs | null, ...children: Child[]): HTMLElementTagNameMap[K] {
  const el = document.createElement(tag);
  if (attrs) {
    for (const [k, v] of Object.entries(attrs)) {
      if (v === null || v === undefined || v === false) continue;
      if (k.startsWith('on') && typeof v === 'function') {
        el.addEventListener(k.slice(2).toLowerCase(), v as EventListener);
      } else if (k === 'class') {
        el.className = String(v);
      } else if (v === true) {
        el.setAttribute(k, '');
      } else {
        el.setAttribute(k, String(v));
      }
    }
  }
  append(el, ...children);
  return el;
}

export function append(el: Element, ...children: Child[]): void {
  for (const c of children) {
    if (c === null || c === undefined || c === false) continue;
    el.appendChild(typeof c === 'string' || typeof c === 'number' ? document.createTextNode(String(c)) : c);
  }
}

export function clear(el: Element): void {
  while (el.firstChild) el.removeChild(el.firstChild);
}

// ---------------------------------------------------------------------------
// Sheet stack
// ---------------------------------------------------------------------------

interface SheetEntry { id: number; el: HTMLElement; onClose: () => void }
const stack: SheetEntry[] = [];
let seq = 0;
let popInstalled = false;
/** popstate events caused by our own history.back() after a UI close — must not close another sheet. */
let ignorePops = 0;

function installPop(): void {
  if (popInstalled) return;
  popInstalled = true;
  window.addEventListener('popstate', () => {
    if (ignorePops > 0) {
      ignorePops -= 1;
      return;
    }
    const top = stack[stack.length - 1];
    if (top) closeEntry(top, false);
  });
  window.addEventListener('keydown', (ev) => {
    if (ev.key === 'Escape' && stack.length) closeSheetTop();
  });
}

function closeEntry(entry: SheetEntry, viaUi: boolean): void {
  const i = stack.indexOf(entry);
  if (i < 0) return;
  stack.splice(i, 1);
  entry.el.remove();
  document.body.classList.toggle('rb-sheet-open', stack.length > 0);
  try {
    entry.onClose();
  } catch (err) {
    console.error('[buddy] sheet onClose failed', err);
  }
  if (viaUi && (history.state as { rbSheet?: number } | null)?.rbSheet === entry.id) {
    ignorePops += 1;
    history.back();
  }
}

export interface SheetHandle { close(): void; readonly el: HTMLElement }

/** Mounts a full-screen sheet; pushes a history entry so Back closes it. */
export function openSheet(content: HTMLElement, opts: { label: string; onClose?: () => void; className?: string }): SheetHandle {
  installPop();
  const id = ++seq;
  const backdrop = h('div', { class: `rb-sheet ${opts.className ?? ''}`.trim(), role: 'dialog', 'aria-modal': 'true', 'aria-label': opts.label });
  backdrop.appendChild(content);
  backdrop.addEventListener('click', (ev) => {
    if (ev.target === backdrop) handle.close();
  });
  const entry: SheetEntry = { id, el: backdrop, onClose: opts.onClose ?? (() => undefined) };
  stack.push(entry);
  document.body.appendChild(backdrop);
  document.body.classList.add('rb-sheet-open');
  history.pushState({ ...(history.state ?? {}), rbSheet: id }, '');
  const handle: SheetHandle = {
    el: backdrop,
    close: () => closeEntry(entry, true),
  };
  return handle;
}

export function closeSheetTop(): void {
  const top = stack[stack.length - 1];
  if (top) closeEntry(top, true);
}

/** Two-tap confirm for destructive buttons (no blocking `confirm()` dialogs). */
export function armConfirm(btn: HTMLButtonElement, idleLabel: string, armedLabel: string, windowMs = 3_000): boolean {
  if (btn.dataset.armed === '1') {
    btn.dataset.armed = '';
    btn.textContent = idleLabel;
    return true;
  }
  btn.dataset.armed = '1';
  btn.textContent = armedLabel;
  window.setTimeout(() => {
    if (btn.dataset.armed === '1') {
      btn.dataset.armed = '';
      btn.textContent = idleLabel;
    }
  }, windowMs);
  return false;
}

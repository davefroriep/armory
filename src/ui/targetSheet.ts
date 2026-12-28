import { wattsForRpm } from '../domain/airbikeCurve';
import { recoveryLimitBpm } from '../domain/gate';
import { fmtPace } from '../domain/gps';
import {
  PHASE_COLOR, applyProgramPhaseOverrides, clampEdgeDuration, clampPhaseTarget, clampProgramTarget,
  clampTreadIncline, defaultPhaseSetpoint, effectiveProgramTarget, fmtDur, fmtMiles, fmtRpm, formatProgramTarget,
  isEdgeDurationPhase, isPrimaryPhase, plannedDistanceMiles, programPhaseOverridesEqual, pruneProgramPhaseOverrides,
  summarizeProgramPhases, totalSeconds, workSeconds,
  type PhaseKind, type PhaseSetpointOverride, type Program, type ProgramPhaseOverrides,
} from '../domain/programs';
import { getSettings, updateSettings } from '../store/settings';
import { esc, syncModalInert, wireModalBackdrop } from './dom';
import { toast } from './lifts/kit';

const PENDING_PHASE_OVERRIDES_KEY = 'armory.pendingPhaseOverrides.v1';
const PENDING_TTL_MS = 120_000;

export function stashPendingPhaseOverrides(programId: string, overrides: ProgramPhaseOverrides): void {
  if (typeof sessionStorage === 'undefined') return;
  try {
    sessionStorage.setItem(
      PENDING_PHASE_OVERRIDES_KEY,
      JSON.stringify({ programId, overrides, atMs: Date.now() }),
    );
  } catch { /* ignore private mode quota errors */ }
}

export function consumePendingPhaseOverrides(programId: string): ProgramPhaseOverrides | null {
  if (typeof sessionStorage === 'undefined') return null;
  try {
    const raw = sessionStorage.getItem(PENDING_PHASE_OVERRIDES_KEY);
    if (!raw) return null;
    sessionStorage.removeItem(PENDING_PHASE_OVERRIDES_KEY);
    const parsed = JSON.parse(raw) as { programId?: string; overrides?: ProgramPhaseOverrides; atMs?: number };
    if (parsed.programId !== programId) return null;
    if (typeof parsed.atMs === 'number' && Date.now() - parsed.atMs > PENDING_TTL_MS) return null;
    return parsed.overrides && typeof parsed.overrides === 'object' ? parsed.overrides : {};
  } catch {
    return null;
  }
}

function clonePhaseOverrides(src: ProgramPhaseOverrides | null | undefined): ProgramPhaseOverrides {
  if (!src) return {};
  const out: ProgramPhaseOverrides = {};
  for (const [k, v] of Object.entries(src)) {
    if (v && typeof v === 'object') out[k as PhaseKind] = { ...v };
  }
  return out;
}

export interface ProgramTargetSheetOpts {
  baseProgram: Program;
  /** Optional live program in `hud` mode so rep/ratio adjustments stay visible in the setpoint list. */
  liveProgram?: Program;
  mode: 'hud' | 'schedule';
  guest?: boolean;
  /** Current live session primary target (defaults to saved target). */
  currentTarget?: number | null;
  /** Current live session per-phase overrides (defaults to saved overrides). */
  currentPhaseOverrides?: ProgramPhaseOverrides | null;
  /** Plan slot key when opened from Home/Equipment Today menu. */
  planSlot?: string;
  /** Called in `hud` mode when user applies setpoints for this workout only. */
  onApplyToday?: (target: number | null, phaseOverrides: ProgramPhaseOverrides) => void;
  /** Called when user saves new persistent default setpoints. */
  onSaveDefault?: (target: number | null, phaseOverrides: ProgramPhaseOverrides) => void;
}

/**
 * Opt-in Targets & Setpoints bottom sheet (never shown automatically on load or Start).
 * Works cohesively across Treadmill, Spin, and AirBike (Z2, Z5, and HIIT): every editable phase
 * row (Warm-Up, Jog/Work/Zone 2, Walk/Easy/Float, Cool-Down) can be tapped and adjusted for
 * today's workout or saved as the new default.
 */
export function openProgramTargetsSheet(opts: ProgramTargetSheetOpts): () => void {
  const { baseProgram, mode, guest = false } = opts;
  const shapeProgram = opts.liveProgram ?? baseProgram;
  const eq = baseProgram.equipment ?? 'airbike';
  const isTread = eq === 'treadmill' || baseProgram.segments.some((g) => g.mph != null);
  const isSpin = eq === 'spin' || baseProgram.segments.some((g) => g.watts != null);
  const unit = isTread ? 'mph' : isSpin ? 'W' : 'RPM';
  const steps = isTread ? [-0.5, -0.1, 0.1, 0.5] : isSpin ? [-25, -5, 5, 25] : [-5, -1, 1, 5];
  const fmtVal = (v: number) => (isTread ? v.toFixed(1) : String(Math.round(v)));

  const st = getSettings();
  let savedTarget = effectiveProgramTarget(baseProgram, st.programTargets);
  let savedOverrides = pruneProgramPhaseOverrides(baseProgram, st.programPhaseOverrides?.[baseProgram.id]);

  const initialTarget = opts.currentTarget !== undefined ? opts.currentTarget : savedTarget;
  const initialOverrides = opts.currentPhaseOverrides !== undefined
    ? pruneProgramPhaseOverrides(baseProgram, opts.currentPhaseOverrides)
    : clonePhaseOverrides(savedOverrides);

  let draftTarget: number | null = initialTarget;
  let draftOverrides: ProgramPhaseOverrides = clonePhaseOverrides(initialOverrides);

  const hrGated = !guest && st.recoveryMode === 'gated' && shapeProgram.segments.some((g) => g.gate);
  const hrLimit = recoveryLimitBpm(st.hrMax, st.recoveryHrPct);

  const buildPreview = (target: number | null, overrides: ProgramPhaseOverrides): Program =>
    applyProgramPhaseOverrides(shapeProgram, target, overrides, 0, { resetToBase: baseProgram });

  const initialPhases = summarizeProgramPhases(buildPreview(draftTarget, draftOverrides), { hrGated });
  const editablePhases = initialPhases.filter((r) => r.editable);
  const canAdjust = editablePhases.length > 0;
  let selectedKind: PhaseKind | null =
    editablePhases.find((r) => r.primary)?.kind ?? editablePhases[0]?.kind ?? null;

  const phaseRefSeg = (kind: PhaseKind) =>
    baseProgram.segments.find((g) => g.kind === kind) ?? shapeProgram.segments.find((g) => g.kind === kind);

  const savedValueFor = (kind: PhaseKind): { target: number | null; incline: number | null; seconds: number | null } => {
    const def = defaultPhaseSetpoint(baseProgram, kind);
    const ov = savedOverrides[kind];
    return {
      target: isPrimaryPhase(kind) ? (savedTarget ?? def.target) : (ov?.target ?? def.target),
      incline: ov?.incline ?? def.incline,
      seconds: isEdgeDurationPhase(kind) ? (ov?.seconds ?? def.seconds) : null,
    };
  };

  const draftValueFor = (kind: PhaseKind): { target: number | null; incline: number | null; seconds: number | null } => {
    const def = defaultPhaseSetpoint(baseProgram, kind);
    const ov = draftOverrides[kind];
    return {
      target: isPrimaryPhase(kind) ? (draftTarget ?? def.target) : (ov?.target ?? def.target),
      incline: ov?.incline ?? def.incline,
      seconds: isEdgeDurationPhase(kind) ? (ov?.seconds ?? def.seconds) : null,
    };
  };

  const phaseDiffersFromSaved = (kind: PhaseKind): boolean => {
    const a = draftValueFor(kind);
    const b = savedValueFor(kind);
    return a.target !== b.target || a.incline !== b.incline || a.seconds !== b.seconds;
  };

  const setPhaseField = (kind: PhaseKind, patch: Partial<PhaseSetpointOverride>): void => {
    if (isPrimaryPhase(kind) && patch.target !== undefined) {
      draftTarget = clampProgramTarget(baseProgram, patch.target);
    }
    const next: ProgramPhaseOverrides = clonePhaseOverrides(draftOverrides);
    const cur: PhaseSetpointOverride = { ...(next[kind] ?? {}) };
    if (!isPrimaryPhase(kind) && patch.target !== undefined) {
      cur.target = clampPhaseTarget(baseProgram, kind, patch.target);
    }
    if (patch.incline !== undefined) {
      cur.incline = clampTreadIncline(patch.incline);
    }
    if (isEdgeDurationPhase(kind) && patch.seconds !== undefined) {
      cur.seconds = clampEdgeDuration(patch.seconds);
    }
    next[kind] = cur;
    draftOverrides = pruneProgramPhaseOverrides(baseProgram, next);
  };

  const resetPhaseToSaved = (kind: PhaseKind): void => {
    if (isPrimaryPhase(kind)) draftTarget = savedTarget;
    const next = clonePhaseOverrides(draftOverrides);
    if (savedOverrides[kind]) next[kind] = { ...savedOverrides[kind] };
    else delete next[kind];
    draftOverrides = pruneProgramPhaseOverrides(baseProgram, next);
  };

  const resetAllToSaved = (): void => {
    draftTarget = savedTarget;
    draftOverrides = clonePhaseOverrides(savedOverrides);
  };

  const el = document.createElement('div');
  el.className = 'modal';
  el.id = 'targetsSheet';
  el.innerHTML = `<div class="sheet tgt-sheet" role="dialog" aria-modal="true" aria-label="Targets and setpoints">
    <h2>${guest ? `Guest · ${esc(baseProgram.name)}` : esc(baseProgram.name)}</h2>
    <p class="tgt-sheet-sub" id="tgtSub"></p>
    ${canAdjust ? `
      <div class="tgt-box">
        <div class="tgt-phase-head" id="tgtPhaseHead"></div>
        <div class="guest-tgt-val" id="tgtVal"></div>
        <div class="tgt-delta" id="tgtDelta"></div>
        <div class="guest-tgt-btns" id="tgtStepBtns">
          ${steps.map((d) => `<button type="button" data-tstep="${d}">${d > 0 ? `+${d}` : d}</button>`).join('')}
        </div>
        <div class="tgt-extras" id="tgtExtras"></div>
        <div class="tgt-resets" id="tgtResets"></div>
      </div>
    ` : ''}
    <div class="tgt-sec-row">
      <span class="tgt-sec">SETPOINTS</span>
      ${editablePhases.length > 1 ? '<span class="tgt-sec-hint">Tap a phase to edit</span>' : ''}
    </div>
    <div class="phase-list" id="tgtPhases"></div>
    <div class="tgt-acts" id="tgtActs"></div>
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

  const paint = (): void => {
    const preview = buildPreview(draftTarget, draftOverrides);
    const phases = summarizeProgramPhases(preview, { hrGated });

    const subEl = el.querySelector<HTMLElement>('#tgtSub')!;
    const total = totalSeconds(preview);
    const work = workSeconds(preview);
    const distMi = plannedDistanceMiles(preview);
    const subParts = [
      distMi > 0 ? fmtMiles(distMi, true) : '',
      total ? `${fmtDur(total)} total` : '',
      work ? `${fmtDur(work)} work` : '',
      shapeProgram.segments.some((g) => g.gate)
        ? (hrGated ? `HR-gated ≤ ${hrLimit} bpm` : 'Fixed timers')
        : '',
    ].filter(Boolean);
    subEl.textContent = subParts.join(' · ');
    subEl.hidden = subParts.length === 0;

    if (selectedKind && !phases.some((r) => r.kind === selectedKind && r.editable)) {
      selectedKind = phases.find((r) => r.editable && r.primary)?.kind
        ?? phases.find((r) => r.editable)?.kind
        ?? null;
    }

    const listEl = el.querySelector<HTMLElement>('#tgtPhases')!;
    listEl.innerHTML = phases.length
      ? phases.map((r) => {
          const isSel = r.editable && r.kind === selectedKind;
          const isMod = r.editable && phaseDiffersFromSaved(r.kind);
          const tone = PHASE_COLOR[r.kind];
          if (r.editable) {
            return `<button type="button" class="phase-row editable${isSel ? ' selected' : ''}${isMod ? ' mod' : ''}" data-phase-kind="${r.kind}" aria-pressed="${isSel ? 'true' : 'false'}" style="--phase-c:${tone}">
              <i class="phase-dot" style="background:${tone}"></i>
              <span class="phase-main"><b>${esc(r.label)}${isMod ? '<em class="phase-mod-dot" aria-label="Modified"></em>' : ''}</b><small>${esc(r.durationText)}</small></span>
              <span class="phase-tgt">${esc(r.targetText)}</span>
            </button>`;
          }
          return `<div class="phase-row readonly">
            <i class="phase-dot" style="background:${tone}"></i>
            <span class="phase-main"><b>${esc(r.label)}</b><small>${esc(r.durationText)}</small></span>
            <span class="phase-tgt">${esc(r.targetText)}</span>
          </div>`;
        }).join('')
      : `<div class="phase-row readonly"><span class="phase-main"><b>Free Ride</b><small>No fixed intervals</small></span><span class="phase-tgt">Open</span></div>`;

    const primaryChangedFromSaved = draftTarget !== savedTarget;
    const overridesChangedFromSaved = !programPhaseOverridesEqual(draftOverrides, savedOverrides);
    const anyChangedFromSaved = primaryChangedFromSaved || overridesChangedFromSaved;
    const anyChangedFromCurrent =
      draftTarget !== initialTarget || !programPhaseOverridesEqual(draftOverrides, initialOverrides);
    const onlyPrimaryChangedFromSaved = primaryChangedFromSaved && !overridesChangedFromSaved;

    if (canAdjust && selectedKind) {
      const selRow = phases.find((r) => r.kind === selectedKind);
      const cur = draftValueFor(selectedKind);
      const sav = savedValueFor(selectedKind);
      const refSeg = phaseRefSeg(selectedKind);
      const tone = PHASE_COLOR[selectedKind];

      const headEl = el.querySelector<HTMLElement>('#tgtPhaseHead')!;
      headEl.innerHTML = `<span class="tgt-phase-pill" style="--phase-c:${tone}"><i class="phase-dot" style="background:${tone}"></i><b>${esc(selRow?.label ?? selectedKind.toUpperCase())}</b></span>
        <span class="tgt-phase-dur">${esc(selRow?.durationText ?? '')}</span>`;

      const valEl = el.querySelector<HTMLElement>('#tgtVal')!;
      const stepBtnsEl = el.querySelector<HTMLElement>('#tgtStepBtns')!;
      if (cur.target != null) {
        valEl.hidden = false;
        stepBtnsEl.hidden = false;
        valEl.innerHTML = isTread
          ? `<b>${cur.target.toFixed(1)} mph</b><small>${fmtPace(3600 / cur.target)} /mi</small>`
          : isSpin
            ? `<b>${Math.round(cur.target)} W</b><small>~${fmtRpm(refSeg?.rpm ?? 85)} RPM</small>`
            : `<b>${Math.round(cur.target)} RPM</b><small>${Math.round(wattsForRpm(cur.target))} W</small>`;
      } else {
        valEl.hidden = true;
        stepBtnsEl.hidden = true;
      }

      const deltaParts: string[] = [];
      if (cur.target != null && sav.target != null && cur.target !== sav.target) {
        const d = isTread ? Math.round((cur.target - sav.target) * 10) / 10 : Math.round(cur.target - sav.target);
        deltaParts.push(`${d > 0 ? '+' : '−'}${fmtVal(Math.abs(d))} ${unit}`);
      }
      if (cur.incline != null && sav.incline != null && cur.incline !== sav.incline) {
        const d = Math.round((cur.incline - sav.incline) * 10) / 10;
        deltaParts.push(`${d > 0 ? '+' : '−'}${Math.abs(d).toFixed(1)}% grade`);
      }
      if (cur.seconds != null && sav.seconds != null && cur.seconds !== sav.seconds) {
        const d = cur.seconds - sav.seconds;
        deltaParts.push(`${d > 0 ? '+' : '−'}${fmtDur(Math.abs(d))}`);
      }

      const deltaEl = el.querySelector<HTMLElement>('#tgtDelta')!;
      const phaseChanged = deltaParts.length > 0;
      if (phaseChanged) {
        deltaEl.textContent = `${deltaParts.join(' · ')} vs ${guest ? "Dave's" : 'saved'}`;
      } else if (cur.target != null) {
        const baseDesc = isTread
          ? `${cur.target.toFixed(1)} mph${cur.incline != null ? ` · ${cur.incline.toFixed(1)}%` : ''}`
          : isSpin
            ? `${Math.round(cur.target)} W`
            : `${Math.round(cur.target)} RPM (${Math.round(wattsForRpm(cur.target))} W)`;
        deltaEl.textContent = guest
          ? `Matching Dave's target · ${baseDesc}`
          : `Saved default · ${baseDesc}`;
      } else {
        deltaEl.textContent = guest ? "Matching Dave's default" : 'Saved default';
      }
      deltaEl.classList.toggle('mod', phaseChanged);

      const extras: string[] = [];
      if (isTread && cur.incline != null) {
        extras.push(`<div class="tgt-extra-row">
          <span class="tgt-extra-lbl">GRADE</span>
          <div class="tgt-extra-ctl">
            <button type="button" data-incstep="-0.5" ${cur.incline <= 0 ? 'disabled' : ''}>−0.5%</button>
            <b>${cur.incline.toFixed(1)}%</b>
            <button type="button" data-incstep="0.5" ${cur.incline >= 10 ? 'disabled' : ''}>+0.5%</button>
          </div>
        </div>`);
      }
      if (isEdgeDurationPhase(selectedKind) && cur.seconds != null) {
        extras.push(`<div class="tgt-extra-row">
          <span class="tgt-extra-lbl">TIME</span>
          <div class="tgt-extra-ctl">
            <button type="button" data-durstep="-30" ${cur.seconds <= 30 ? 'disabled' : ''}>−30s</button>
            <b>${fmtDur(cur.seconds)}</b>
            <button type="button" data-durstep="30" ${cur.seconds >= 900 ? 'disabled' : ''}>+30s</button>
          </div>
        </div>`);
      }
      const extrasEl = el.querySelector<HTMLElement>('#tgtExtras')!;
      extrasEl.innerHTML = extras.join('');
      extrasEl.hidden = extras.length === 0;

      const otherModified = phases.some((r) => r.editable && r.kind !== selectedKind && phaseDiffersFromSaved(r.kind));
      const resetsEl = el.querySelector<HTMLElement>('#tgtResets')!;
      const lbl = selRow?.label ?? selectedKind.toUpperCase();
      if (phaseChanged && otherModified) {
        resetsEl.innerHTML = `<button class="btn sm" type="button" data-reset="phase">Reset ${esc(lbl)}</button>
          <button class="btn sm" type="button" data-reset="all">Reset all to saved</button>`;
      } else if (otherModified) {
        resetsEl.innerHTML = `<button class="btn sm" type="button" data-reset="all">Reset all to saved</button>`;
      } else {
        resetsEl.innerHTML = `<button class="btn sm" type="button" data-reset="phase" ${phaseChanged ? '' : 'disabled'}>Reset ${esc(lbl)} to saved</button>`;
      }
    }

    const actsEl = el.querySelector<HTMLElement>('#tgtActs')!;
    const primarySuffix = onlyPrimaryChangedFromSaved && draftTarget != null
      ? ` (${fmtVal(draftTarget)} ${unit})`
      : '';
    const saveLbl = onlyPrimaryChangedFromSaved && draftTarget != null
      ? `Save ${fmtVal(draftTarget)} ${unit} as default`
      : 'Save as default';

    if (mode === 'hud') {
      if (!canAdjust) {
        actsEl.innerHTML = `<button class="btn primary big" type="button" data-tact="close">Done</button>`;
      } else if (guest) {
        actsEl.innerHTML = anyChangedFromCurrent
          ? `<button class="btn primary big" type="button" data-tact="apply">Apply for this workout${esc(primarySuffix)}</button>
             <button class="btn big" type="button" data-tact="close">Cancel</button>`
          : `<button class="btn primary big" type="button" data-tact="close">Done</button>`;
      } else if (anyChangedFromCurrent || anyChangedFromSaved) {
        actsEl.innerHTML = `<button class="btn primary big" type="button" data-tact="apply">Apply for this workout${esc(primarySuffix || ' (today only)')}</button>
          ${anyChangedFromSaved ? `<button class="btn big" type="button" data-tact="save">${esc(saveLbl)}</button>` : ''}
          <button class="btn big" type="button" data-tact="close">Cancel</button>`;
      } else {
        actsEl.innerHTML = `<button class="btn primary big" type="button" data-tact="close">Done</button>`;
      }
    } else {
      const startLbl = anyChangedFromSaved
        ? (onlyPrimaryChangedFromSaved && draftTarget != null
            ? `Start at ${fmtVal(draftTarget)} ${unit} (today only)`
            : 'Start workout (today only)')
        : 'Start workout';
      actsEl.innerHTML = `<button class="btn primary big" type="button" data-tact="start">${esc(startLbl)}</button>
        ${canAdjust && anyChangedFromSaved ? `<button class="btn big" type="button" data-tact="save">${esc(saveLbl)}</button>` : ''}
        <button class="btn big" type="button" data-tact="close">Close</button>`;
    }
  };

  paint();
  offBackdrop = wireModalBackdrop(el, close);

  el.addEventListener('click', (e) => {
    const t = e.target as HTMLElement;

    const phaseBtn = t.closest<HTMLElement>('[data-phase-kind]');
    if (phaseBtn) {
      selectedKind = phaseBtn.dataset.phaseKind as PhaseKind;
      paint();
      return;
    }

    const stepBtn = t.closest<HTMLElement>('[data-tstep]');
    if (stepBtn && selectedKind) {
      const cur = draftValueFor(selectedKind);
      if (cur.target != null) {
        setPhaseField(selectedKind, { target: cur.target + Number(stepBtn.dataset.tstep) });
        paint();
      }
      return;
    }

    const incBtn = t.closest<HTMLElement>('[data-incstep]');
    if (incBtn && selectedKind) {
      const cur = draftValueFor(selectedKind);
      if (cur.incline != null) {
        setPhaseField(selectedKind, { incline: cur.incline + Number(incBtn.dataset.incstep) });
        paint();
      }
      return;
    }

    const durBtn = t.closest<HTMLElement>('[data-durstep]');
    if (durBtn && selectedKind && isEdgeDurationPhase(selectedKind)) {
      const cur = draftValueFor(selectedKind);
      if (cur.seconds != null) {
        setPhaseField(selectedKind, { seconds: cur.seconds + Number(durBtn.dataset.durstep) });
        paint();
      }
      return;
    }

    const rstBtn = t.closest<HTMLElement>('[data-reset]');
    if (rstBtn) {
      if (rstBtn.dataset.reset === 'all') resetAllToSaved();
      else if (selectedKind) resetPhaseToSaved(selectedKind);
      paint();
      return;
    }

    const act = t.closest<HTMLElement>('[data-tact]')?.dataset.tact;
    if (!act) return;
    if (act === 'close') {
      close();
      return;
    }
    if (act === 'apply') {
      opts.onApplyToday?.(draftTarget, clonePhaseOverrides(draftOverrides));
      close();
      return;
    }
    if (act === 'save') {
      const curSettings = getSettings();
      const nextTargets = { ...(curSettings.programTargets ?? {}) };
      if (draftTarget != null) nextTargets[baseProgram.id] = draftTarget;
      const nextPhaseMap = { ...(curSettings.programPhaseOverrides ?? {}) };
      const cleaned = pruneProgramPhaseOverrides(baseProgram, draftOverrides);
      if (Object.keys(cleaned).length > 0) nextPhaseMap[baseProgram.id] = cleaned;
      else delete nextPhaseMap[baseProgram.id];
      updateSettings({ programTargets: nextTargets, programPhaseOverrides: nextPhaseMap });
      const hadPhase = Object.keys(savedOverrides).length > 0;
      savedTarget = draftTarget;
      savedOverrides = clonePhaseOverrides(cleaned);
      opts.onSaveDefault?.(draftTarget, clonePhaseOverrides(cleaned));
      toast(
        draftTarget != null && !hadPhase && Object.keys(cleaned).length === 0
          ? `Saved ${formatProgramTarget(baseProgram, draftTarget)} as default`
          : `Saved ${baseProgram.name} setpoints as default`,
      );
      if (mode === 'hud') close();
      else paint();
      return;
    }
    if (act === 'start') {
      const params = new URLSearchParams();
      if (opts.planSlot) params.set('pick', opts.planSlot);
      if (canAdjust && draftTarget != null && savedTarget != null && draftTarget !== savedTarget) {
        params.set('target', String(draftTarget));
      }
      if (canAdjust && !programPhaseOverridesEqual(draftOverrides, savedOverrides)) {
        stashPendingPhaseOverrides(baseProgram.id, clonePhaseOverrides(draftOverrides));
      }
      const qs = params.toString();
      close();
      location.hash = `#/${eq}/p/${baseProgram.id}${qs ? `?${qs}` : ''}`;
    }
  });

  document.body.appendChild(el);
  syncModalInert();
  return close;
}

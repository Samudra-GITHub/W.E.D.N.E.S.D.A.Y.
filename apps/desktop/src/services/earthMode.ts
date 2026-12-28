import { useSyncExternalStore } from 'react';

/** What the World screen is doing: the live planet, the Time Machine, Orbit tracking, or the Moon. */
export type EarthMode = 'live' | 'time' | 'orbit' | 'moon';
export type Body = 'earth' | 'moon';

let mode: EarthMode = 'live';
/** The body last requested from the Earth screen, so a mode change asks for it only once. */
let requestedBody: Body = 'earth';
const listeners = new Set<() => void>();

export function setEarthMode(next: EarthMode): void {
  if (next === mode) return;
  mode = next;
  listeners.forEach((l) => l());
}

export function bodyForMode(m: EarthMode): Body {
  return m === 'moon' ? 'moon' : 'earth';
}

export function currentMode(): EarthMode {
  return mode;
}

export function requestedBodyNow(): Body {
  return requestedBody;
}

/** The Earth screen is showing (or was asked to show) this body; keep the mode in step. */
export function noteBody(body: Body): void {
  requestedBody = body;
  if (body === 'moon') setEarthMode('moon');
  else if (mode === 'moon') setEarthMode('live');
}

/** After actions are queued: the last body they ask for, if any, decides the mode. */
export function noteBodyFromActions(actions: { type: string; body?: unknown }[]): void {
  const last = [...actions].reverse().find((a) => a.type === 'set_body');
  if (last && (last.body === 'earth' || last.body === 'moon')) noteBody(last.body);
}

export function _resetEarthModeForTest(): void {
  mode = 'live';
  requestedBody = 'earth';
}

export function useEarthMode(): EarthMode {
  return useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => listeners.delete(l);
    },
    () => mode
  );
}

/** Group a history's records by UTC day, in date order, keeping every day in the range. */
export function recordsByDay<T extends { time_utc?: string }>(records: T[], start: string, end: string): { day: string; records: T[] }[] {
  const days: { day: string; records: T[] }[] = [];
  const index = new Map<string, T[]>();
  const first = Date.parse(`${start}T00:00:00Z`);
  const last = Date.parse(`${end}T00:00:00Z`);
  if (!Number.isFinite(first) || !Number.isFinite(last) || last < first) return days;
  for (let t = first; t <= last; t += 86400000) {
    const day = new Date(t).toISOString().slice(0, 10);
    const list: T[] = [];
    index.set(day, list);
    days.push({ day, records: list });
  }
  for (const r of records) {
    const day = r.time_utc?.slice(0, 10);
    if (day && index.has(day)) index.get(day)!.push(r);
  }
  return days;
}

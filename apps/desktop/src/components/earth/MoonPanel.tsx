import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Icon } from '../ui/Icon';
import { queueEarthActions } from '../../services/earthActions';
import { ago } from '../../services/earthLocation';
import { LunarSite, MissionType, MoonFeatureRecord, MoonSpacecraftRecord, toMoonSiteRecord } from '../../services/moonActions';
import './EarthPanels.css';

interface Catalog {
  retrieved_at: string;
  sources: { name: string; url: string; attribution: string; source_updated?: string }[];
  agencies: string[];
  sites: LunarSite[];
  features: MoonFeatureRecord[];
}

interface Spacecraft {
  id: string;
  name: string;
  agency: string;
  status: MoonSpacecraftRecord['status'];
  status_basis: string;
  tracking: 'live' | 'no_current_ephemeris' | 'unavailable';
  tracking_details?: string;
  current?: { time_utc: string; latitude: number; longitude: number; altitude_km: number };
  orbit?: { source: string; retrieved_at: string; samples: { time_utc: string; latitude: number; longitude: number; altitude_km: number }[] };
}

interface Tracking {
  retrieved_at: string;
  attribution: string;
  spacecraft: Spacecraft[];
}

type Outcome = 'all' | 'landed' | 'failed' | 'impact';
const FIRST_YEAR = 1959;
const THIS_YEAR = new Date().getUTCFullYear();
const STEP_MS = 700;
const TRACKING_REFRESH_MS = 10 * 60 * 1000;
const MISSION_WORDS: Record<MissionType, string> = { lander: 'Landers', impactor: 'Impactors', orbiter: 'Orbiters', stage: 'Spent stages' };
const PRECISION_WORDS = { confirmed: 'Seen in LRO images', approximate: 'Approximate', uncertain: 'Uncertain', unknown: 'No published location' };
const TRACKING_WORDS = { live: 'Live ephemeris', no_current_ephemeris: 'No current ephemeris', unavailable: 'Position unavailable' };

async function getJson<T>(url: string): Promise<T> {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

/** A list row's date, agency and location, leaving out what the source doesn't give. */
function meta(site: LunarSite, where: string, note?: string | null): string {
  return [site.date_utc ?? site.year, site.agency, where, note].filter((p) => p != null && p !== '').join(' · ');
}

function matchesOutcome(site: LunarSite, outcome: Outcome): boolean {
  if (outcome === 'all') return true;
  if (outcome === 'failed') return site.kind === 'failed_landing';
  if (outcome === 'impact') return site.layers.includes('impacts');
  return site.kind === 'soft_landing' || site.kind === 'crewed_landing' || site.kind === 'rover';
}

function toSpacecraftRecord(c: Spacecraft): MoonSpacecraftRecord | null {
  if (c.tracking !== 'live' || !c.orbit || c.orbit.samples.length < 2) return null;
  return {
    id: c.id,
    name: c.name,
    agency: c.agency,
    status: c.status,
    source: c.orbit.source,
    samples: c.orbit.samples.map((s) => ({ t: s.time_utc, latitude: s.latitude, longitude: s.longitude, altitude_km: s.altitude_km })),
  };
}

/**
 * The Moon: the Lunar Time Machine over the published record of every landing and
 * impact, and the spacecraft orbiting now. Sites with no published location are listed
 * and never drawn; spacecraft are drawn only from a current JPL Horizons ephemeris.
 */
export const MoonPanel: React.FC = () => {
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [tracking, setTracking] = useState<Tracking | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [trackingError, setTrackingError] = useState<string | null>(null);
  const [agency, setAgency] = useState('all');
  const [missionType, setMissionType] = useState<'all' | MissionType>('all');
  const [outcome, setOutcome] = useState<Outcome>('all');
  const [year, setYear] = useState(THIS_YEAR);
  const [onlyYear, setOnlyYear] = useState(false);
  const [playing, setPlaying] = useState(false);
  // On a phone the open panel would cover the Moon.
  const [collapsed, setCollapsed] = useState(() => window.matchMedia('(max-width: 720px)').matches);
  const timer = useRef<number>();

  useEffect(() => {
    getJson<Catalog>('/api/moon/catalog')
      .then((c) => {
        setCatalog(c);
        queueEarthActions([{ type: 'show_moon_features', features: c.features.slice(0, 200) }], 'Lunar feature names');
      })
      .catch(() => setError('The lunar catalogue could not be loaded from the local core.'));
  }, []);

  // Only the newest request may update the panel and the Moon; leaving the panel retires them all.
  const trackingRequest = useRef(0);
  const loadTracking = useCallback(() => {
    const request = ++trackingRequest.current;
    getJson<Tracking>('/api/moon/spacecraft')
      .then((t) => {
        if (request !== trackingRequest.current) return;
        setTracking(t);
        setTrackingError(null);
        const records = t.spacecraft.map(toSpacecraftRecord).filter((r): r is MoonSpacecraftRecord => r !== null);
        queueEarthActions([{ type: 'show_moon_spacecraft', spacecraft: records }], 'Lunar spacecraft');
      })
      .catch(() => {
        if (request === trackingRequest.current) setTrackingError('Spacecraft tracking could not be reached.');
      });
  }, []);

  useEffect(() => {
    loadTracking();
    const t = window.setInterval(loadTracking, TRACKING_REFRESH_MS);
    return () => {
      window.clearInterval(t);
      trackingRequest.current++;
    };
  }, [loadTracking]);

  const matching = useMemo(() => {
    if (!catalog) return [];
    return catalog.sites.filter(
      (s) =>
        (agency === 'all' || s.agency === agency) &&
        (missionType === 'all' || s.mission_type === missionType) &&
        matchesOutcome(s, outcome) &&
        // A site the source gives no date for shows only while no year is chosen.
        (s.year == null ? !onlyYear && year === THIS_YEAR : onlyYear ? s.year === year : s.year <= year)
    );
  }, [catalog, agency, missionType, outcome, year, onlyYear]);
  const located = useMemo(() => matching.map(toMoonSiteRecord).filter((r) => r !== null), [matching]);
  const filtered = agency !== 'all' || missionType !== 'all' || outcome !== 'all' || onlyYear || year !== THIS_YEAR;

  // What the Moon shows always follows the filters and the playhead.
  useEffect(() => {
    if (!catalog) return;
    queueEarthActions([{ type: 'show_moon_sites', group: 'catalog', sites: located.slice(0, 200) }], 'Lunar Time Machine');
  }, [catalog, located]);

  useEffect(() => {
    if (!playing) return;
    timer.current = window.setInterval(() => {
      setYear((y) => {
        if (y >= THIS_YEAR) {
          setPlaying(false);
          return y;
        }
        return y + 1;
      });
    }, STEP_MS);
    return () => window.clearInterval(timer.current);
  }, [playing]);

  const play = () => {
    if (!playing && year >= THIS_YEAR) setYear(FIRST_YEAR);
    setPlaying((p) => !p);
  };

  const reset = () => {
    setPlaying(false);
    setAgency('all');
    setMissionType('all');
    setOutcome('all');
    setOnlyYear(false);
    setYear(THIS_YEAR);
  };

  const unlocated = matching.length - located.length;

  return (
    <section className="earth-panel earth-panel--moon" aria-label="Lunar Time Machine">
      <header className="earth-panel__head">
        <span className="earth-panel__kicker">Lunar Time Machine</span>
        <button type="button" className="icon-btn icon-btn--sm" onClick={() => setCollapsed((c) => !c)} aria-expanded={!collapsed} aria-label={collapsed ? 'Show the Lunar Time Machine' : 'Hide the Lunar Time Machine'}>
          <Icon name={collapsed ? 'chevronDown' : 'minus'} size={14} />
        </button>
      </header>

      {error && (
        <div className="notice notice--warn" role="alert">
          <Icon name="alert" size={14} />
          <div>{error}</div>
        </div>
      )}
      {!catalog && !error && (
        <div className="earth-panel__loading">
          <span className="spinner" /> Loading the lunar catalogue…
        </div>
      )}

      {catalog && !collapsed && (
        <>
          <div className="moon__filters">
            <label>
              <span>Agency</span>
              <select className="field" value={agency} onChange={(e) => setAgency(e.target.value)}>
                <option value="all">All agencies</option>
                {catalog.agencies.map((a) => (
                  <option key={a} value={a}>
                    {a}
                  </option>
                ))}
              </select>
            </label>
            <label>
              <span>Mission type</span>
              <select className="field" value={missionType} onChange={(e) => setMissionType(e.target.value as 'all' | MissionType)}>
                <option value="all">All types</option>
                {(Object.keys(MISSION_WORDS) as MissionType[]).map((m) => (
                  <option key={m} value={m}>
                    {MISSION_WORDS[m]}
                  </option>
                ))}
              </select>
            </label>
            <label>
              <span>Outcome</span>
              <select className="field" value={outcome} onChange={(e) => setOutcome(e.target.value as Outcome)}>
                <option value="all">All</option>
                <option value="landed">Landed</option>
                <option value="failed">Crashed landing attempts</option>
                <option value="impact">Impacts</option>
              </select>
            </label>
          </div>

          <div className="time__playback">
            <button type="button" className="icon-btn" onClick={play} aria-label={playing ? 'Pause' : 'Play from 1959'}>
              <Icon name={playing ? 'stop' : 'play'} size={15} />
            </button>
            <button type="button" className="icon-btn" onClick={reset} disabled={!filtered} aria-label="Show everything">
              <Icon name="reset" size={15} />
            </button>
            <input
              className="time__slider"
              type="range"
              min={FIRST_YEAR}
              max={THIS_YEAR}
              value={year}
              onChange={(e) => setYear(Number(e.target.value))}
              aria-label="Year"
              aria-valuetext={String(year)}
            />
            <span className="time__day mono">{onlyYear ? year : `≤ ${year}`}</span>
          </div>
          <div className="time__stats" aria-live="polite">
            <span>
              <strong>{located.length}</strong> on the Moon
            </span>
            {unlocated > 0 && (
              <span>
                <strong>{unlocated}</strong> with no published location
              </span>
            )}
            <label className="time__toggle">
              <input type="checkbox" checked={onlyYear} onChange={(e) => setOnlyYear(e.target.checked)} /> Only this year
            </label>
          </div>

          <ol className="moon__list" aria-label="Missions">
            {matching.slice(-60).reverse().map((s) => (
              <li key={s.id}>
                {s.precision === 'unknown' ? (
                  <div className="moon__item moon__item--unlocated">
                    <span className="moon__name">{s.name}</span>
                    <span className="moon__meta">
                      {meta(s, 'No published location', s.note)}
                    </span>
                  </div>
                ) : (
                  <button type="button" className="moon__item" onClick={() => queueEarthActions([{ type: 'select_moon', id: s.id }], `Select ${s.name}`)}>
                    <span className={`moon__mark moon__mark--${s.precision} moon__mark--${s.kind === 'failed_landing' ? 'failed' : s.layers.includes('landings') ? 'landing' : 'impact'}`} aria-hidden="true" />
                    <span className="moon__name">{s.name}</span>
                    <span className="moon__meta">
                      {meta(s, PRECISION_WORDS[s.precision])}
                    </span>
                  </button>
                )}
              </li>
            ))}
          </ol>
          {matching.length > 60 && <p className="small muted">The 60 most recent of {matching.length} are listed; all located ones are on the Moon.</p>}

          <div className="moon__craft">
            <div className="moon__subhead">Spacecraft</div>
            {trackingError && <p className="small orbit__bad">{trackingError}</p>}
            {!tracking && !trackingError && (
              <div className="earth-panel__loading">
                <span className="spinner" /> Asking JPL Horizons…
              </div>
            )}
            {tracking?.spacecraft.map((c) => (
              <div key={c.id} className="moon__craft-row">
                <div>
                  <div className="orbit__title">{c.name}</div>
                  <div className="orbit__meta">
                    {c.agency} · {c.status.replace('_', ' ')} · {TRACKING_WORDS[c.tracking]}
                    {c.current ? ` · ${Math.round(c.current.altitude_km)} km up` : ''}
                  </div>
                  {c.tracking !== 'live' && c.tracking_details && <div className="orbit__meta">{c.tracking_details}</div>}
                </div>
                {c.tracking === 'live' && (
                  <button type="button" className="btn btn--sm" onClick={() => queueEarthActions([{ type: 'select_moon', id: c.id }], `Follow ${c.name}`)}>
                    Follow
                  </button>
                )}
              </div>
            ))}
          </div>

          <details className="time__sources">
            <summary>Sources · catalogue retrieved {catalog.retrieved_at}</summary>
            <ul>
              {catalog.sources.map((s) => (
                <li key={s.name}>
                  <a href={s.url} target="_blank" rel="noreferrer">
                    {s.attribution}
                  </a>
                  {s.source_updated ? ` · updated ${s.source_updated}` : ''}
                </li>
              ))}
              {tracking && (
                <li>
                  {tracking.attribution} · asked {ago(tracking.retrieved_at)}. Positions are samples every 2 minutes, interpolated between samples.
                </li>
              )}
              <li className="muted">
                Seen in LRO images: the hardware or its crater is visible in Lunar Reconnaissance Orbiter Camera images. Approximate: a published estimate from tracking, seismic data or mission reports. Uncertain: sources disagree, or the published site is known to be off.
              </li>
            </ul>
          </details>
        </>
      )}
    </section>
  );
};

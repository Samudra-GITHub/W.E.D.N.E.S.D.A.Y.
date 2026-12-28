/**
 * The Moon's half of the Earth action contract, desktop side. The backend validated
 * these already and the Earth screen checks every record again before drawing it;
 * here each action's shape and size are checked before it is queued.
 */

export type MoonPreset =
  | 'global_moon' | 'near_side' | 'far_side' | 'north_pole' | 'south_pole'
  | 'apollo_region' | 'lunar_south_pole' | 'spacecraft_tracking' | 'impact_sites';
export type MoonLayer = 'landings' | 'impacts' | 'spacecraft' | 'features';
export type Precision = 'confirmed' | 'approximate' | 'uncertain' | 'unknown';
export type SiteKind = 'soft_landing' | 'crewed_landing' | 'rover' | 'failed_landing' | 'impactor' | 'disposal_impact';
export type MissionType = 'lander' | 'impactor' | 'orbiter' | 'stage';

/** A catalogue site as the backend returns it. Unknown-precision sites have no coordinates. */
export interface LunarSite {
  id: string;
  name: string;
  kind: SiteKind;
  layers: ('landings' | 'impacts')[];
  mission_type: MissionType;
  agency: string;
  date_utc?: string;
  year?: number;
  latitude?: number;
  longitude?: number;
  precision: Precision;
  note?: string;
  source: string;
  source_url?: string;
  mission_url?: string;
  imagery_url?: string;
}

/** A site as the Moon view draws it: located, with one link. */
export interface MoonSiteRecord {
  id: string;
  name: string;
  kind: SiteKind;
  layers: ('landings' | 'impacts')[];
  mission_type: MissionType;
  agency: string;
  date_utc?: string;
  year?: number;
  latitude: number;
  longitude: number;
  precision: Exclude<Precision, 'unknown'>;
  note?: string;
  source: string;
  url?: string;
}

export interface MoonFeatureRecord {
  id: string;
  name: string;
  kind: 'mare' | 'oceanus' | 'crater';
  latitude: number;
  longitude: number;
  diameter_km: number;
  source: string;
}

export interface MoonSpacecraftRecord {
  id: string;
  name: string;
  agency: string;
  status: 'operational' | 'in_transit' | 'decommissioned' | 'historical' | 'unknown';
  source: string;
  samples: { t: string; latitude: number; longitude: number; altitude_km: number }[];
}

export type MoonAction =
  | { type: 'set_body'; body: 'earth' | 'moon' }
  | { type: 'moon_preset'; preset: MoonPreset }
  | { type: 'moon_focus'; latitude: number; longitude: number; range?: 'global' | 'regional' | 'local' }
  | { type: 'moon_layer'; layer: MoonLayer; enabled: boolean }
  | { type: 'show_moon_sites'; sites: MoonSiteRecord[]; group?: 'catalog' | 'ask' }
  | { type: 'show_moon_features'; features: MoonFeatureRecord[] }
  | { type: 'show_moon_spacecraft'; spacecraft: MoonSpacecraftRecord[] }
  | { type: 'select_moon'; id: string };

export const MOON_PRESETS: { id: MoonPreset; label: string }[] = [
  { id: 'global_moon', label: 'Global Moon' },
  { id: 'near_side', label: 'Near side' },
  { id: 'far_side', label: 'Far side' },
  { id: 'north_pole', label: 'North pole' },
  { id: 'south_pole', label: 'South pole' },
  { id: 'apollo_region', label: 'Apollo region' },
  { id: 'lunar_south_pole', label: 'Lunar south pole' },
  { id: 'spacecraft_tracking', label: 'Spacecraft tracking' },
  { id: 'impact_sites', label: 'Impact sites' },
];
const PRESET_IDS = MOON_PRESETS.map((p) => p.id);
const LAYERS: MoonLayer[] = ['landings', 'impacts', 'spacecraft', 'features'];
const RANGES = ['global', 'regional', 'local'];
const MOON_TYPES = [
  'set_body', 'moon_preset', 'moon_focus', 'moon_layer',
  'show_moon_sites', 'show_moon_features', 'show_moon_spacecraft', 'select_moon',
];
const ID = /^[A-Za-z0-9:._'()\- ]{1,80}$/;
const inRange = (v: unknown, limit: number): v is number => typeof v === 'number' && Number.isFinite(v) && Math.abs(v) <= limit;
const objects = (v: unknown, max: number): v is Record<string, unknown>[] =>
  Array.isArray(v) && v.length <= max && v.every((r) => r && typeof r === 'object');

export function isMoonActionType(type: unknown): boolean {
  return typeof type === 'string' && MOON_TYPES.includes(type);
}

export function validateMoonAction(a: Record<string, unknown>): MoonAction | null {
  switch (a.type) {
    case 'set_body':
      return a.body === 'earth' || a.body === 'moon' ? { type: 'set_body', body: a.body } : null;
    case 'moon_preset':
      return PRESET_IDS.includes(a.preset as MoonPreset) ? { type: 'moon_preset', preset: a.preset as MoonPreset } : null;
    case 'moon_focus':
      if (!inRange(a.latitude, 90) || !inRange(a.longitude, 180)) return null;
      return {
        type: 'moon_focus',
        latitude: a.latitude,
        longitude: a.longitude,
        range: RANGES.includes(a.range as string) ? (a.range as 'global' | 'regional' | 'local') : 'regional',
      };
    case 'moon_layer':
      return LAYERS.includes(a.layer as MoonLayer) && typeof a.enabled === 'boolean'
        ? { type: 'moon_layer', layer: a.layer as MoonLayer, enabled: a.enabled }
        : null;
    case 'show_moon_sites':
      if (!objects(a.sites, 200)) return null;
      return {
        type: 'show_moon_sites',
        sites: (a.sites as unknown as MoonSiteRecord[]).filter((s) => s.precision !== ('unknown' as string)),
        group: a.group === 'ask' ? 'ask' : 'catalog',
      };
    case 'show_moon_features':
      return objects(a.features, 200) ? { type: 'show_moon_features', features: a.features as unknown as MoonFeatureRecord[] } : null;
    case 'show_moon_spacecraft':
      if (!objects(a.spacecraft, 12)) return null;
      return {
        type: 'show_moon_spacecraft',
        // Fewer than two samples is not an ephemeris; such a spacecraft is not sent at all.
        spacecraft: (a.spacecraft as unknown as MoonSpacecraftRecord[]).filter(
          (c) => Array.isArray(c.samples) && c.samples.length >= 2 && c.samples.length <= 240
        ),
      };
    case 'select_moon':
      return typeof a.id === 'string' && ID.test(a.id) ? { type: 'select_moon', id: a.id } : null;
    default:
      return null;
  }
}

/** Plain words for a Moon action, or null for an Earth action. */
export function describeMoonAction(a: { type: string } & Record<string, unknown>): string | null {
  switch (a.type) {
    case 'set_body':
      return a.body === 'moon' ? 'Travel to the Moon' : 'Return to Earth';
    case 'moon_preset':
      return `Moon camera to ${MOON_PRESETS.find((p) => p.id === a.preset)?.label.toLowerCase() ?? a.preset}`;
    case 'moon_focus':
      return `Fly to ${(a.latitude as number).toFixed(2)}, ${(a.longitude as number).toFixed(2)} on the Moon`;
    case 'moon_layer':
      return `${a.enabled ? 'Turn on' : 'Turn off'} lunar ${a.layer}`;
    case 'show_moon_sites': {
      const n = (a.sites as unknown[]).length;
      return `Show ${n} lunar site${n === 1 ? '' : 's'}`;
    }
    case 'show_moon_features':
      return 'Show lunar feature names';
    case 'show_moon_spacecraft': {
      const n = (a.spacecraft as unknown[]).length;
      return `Track ${n} lunar spacecraft`;
    }
    case 'select_moon':
      return 'Select on the Moon';
    default:
      return null;
  }
}

/** A catalogue site in the shape the Moon view draws, or null when it has no location. */
export function toMoonSiteRecord(site: LunarSite): MoonSiteRecord | null {
  if (site.precision === 'unknown' || site.latitude == null || site.longitude == null) return null;
  const url = site.imagery_url ?? site.mission_url ?? site.source_url;
  return {
    id: site.id,
    name: site.name,
    kind: site.kind,
    layers: site.layers,
    mission_type: site.mission_type,
    agency: site.agency,
    ...(site.date_utc ? { date_utc: site.date_utc } : {}),
    ...(site.year ? { year: site.year } : {}),
    latitude: site.latitude,
    longitude: site.longitude,
    precision: site.precision,
    ...(site.note ? { note: site.note } : {}),
    source: site.source,
    ...(url ? { url } : {}),
  };
}

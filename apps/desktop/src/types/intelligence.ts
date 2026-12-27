/**
 * World Intelligence System — Data Contracts and Layer Types
 * All coordinates, layers, and fixtures adhere to these interfaces.
 */

export interface GeoLocation {
  lat: number;
  lng: number;
  city?: string;
  country?: string;
  region?: string;
}

export type DeviceFixStatus =
  | 'fresh'
  | 'stale'
  | 'unavailable'
  | 'denied'
  | 'error'
  | 'disabled'
  | 'initializing';

export interface DeviceLocationFix {
  latitude?: number | null;
  longitude?: number | null;
  accuracy_m?: number | null;
  timestamp_utc?: string | null;
  status: DeviceFixStatus;
  windows_status?: string | null;
  provider: string;
  is_stale: boolean;
  details?: string | null;
}

export type LocationMode = 'off' | 'once' | 'continuous';

export interface LocationServiceStatus {
  mode?: LocationMode;
  tracking_enabled: boolean;
  is_paused: boolean;
  worker_running: boolean;
  worker_pid?: number | null;
  update_interval_s: number;
  latest_fix?: DeviceLocationFix | null;
  details?: string | null;
}

export interface GeocodedAddress {
  formatted_address: string;
  street_number?: string | null;
  route?: string | null;
  locality?: string | null;
  sublocality?: string | null;
  admin_area?: string | null;
  country?: string | null;
  postal_code?: string | null;
  place_id?: string | null;
}

export interface ReverseGeocodeResponse {
  status: string;
  latitude?: number | null;
  longitude?: number | null;
  address?: GeocodedAddress | null;
  provider: string;
  osm_uri?: string | null;
  attribution?: string | null;
  details?: string | null;
}

export interface PlaceSummary {
  id: string;
  name: string;
  formatted_address?: string | null;
  latitude: number;
  longitude: number;
  types: string[];
  rating?: number | null;
  distance_m?: number | null;
  google_maps_uri?: string | null;
  osm_uri?: string | null;
  attribution?: string | null;
}

export interface NearbySearchResponse {
  status: string;
  query?: string | null;
  category?: string | null;
  center_lat?: number | null;
  center_lng?: number | null;
  radius_m: number;
  places: PlaceSummary[];
  provider: string;
  attribution?: string | null;
  details?: string | null;
}

// ============================================================================
// World feeds — mirrors schemas/contracts.py exactly (ProviderStatus, *Record, *Response)
// ============================================================================

export type ProviderStatusCode = 'ok' | 'empty' | 'stale' | 'rate_limited' | 'timeout' | 'provider_error' | 'not_configured';

export interface FeedEnvelope {
  status: ProviderStatusCode;
  provider: string;
  attribution: string;
  /** ISO-8601 UTC time the backend retrieved (or served from cache) this data. */
  retrieved_at: string;
  is_stale: boolean;
  details?: string | null;
}

export interface EarthquakeRecord {
  id: string;
  title: string;
  magnitude: number;
  place: string;
  latitude: number;
  longitude: number;
  depth_km: number;
  time_utc: string;
  updated_utc?: string | null;
  url?: string | null;
  tsunami_alert: boolean;
  felt_reports?: number | null;
  /** USGS PAGER level: green, yellow, orange, red. */
  alert_level?: string | null;
}

export interface EarthquakesResponse extends FeedEnvelope {
  count: number;
  earthquakes: EarthquakeRecord[];
}

export interface NaturalEventRecord {
  id: string;
  title: string;
  category: string;
  category_title: string;
  latitude: number;
  longitude: number;
  timestamp_utc: string;
  source_url?: string | null;
  description?: string | null;
  geometry_type: string;
  is_closed: boolean;
}

export interface NaturalEventsResponse extends FeedEnvelope {
  count: number;
  events: NaturalEventRecord[];
}

export interface DisasterRecord {
  id: string;
  title: string;
  event_type: string;
  alert_level: string;
  severity?: string | null;
  latitude: number;
  longitude: number;
  country?: string | null;
  /** RFC 2822 or ISO date string, as published by GDACS. */
  timestamp_utc: string;
  url?: string | null;
  details?: string | null;
}

export interface DisastersResponse extends FeedEnvelope {
  count: number;
  disasters: DisasterRecord[];
}

export interface NewsArticleRecord {
  id: string;
  title: string;
  publisher: string;
  url: string;
  published_at_utc: string;
  summary?: string | null;
}

export interface NewsResponse extends FeedEnvelope {
  count: number;
  articles: NewsArticleRecord[];
}

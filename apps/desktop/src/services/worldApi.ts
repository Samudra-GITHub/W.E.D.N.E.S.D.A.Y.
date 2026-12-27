/**
 * World Intelligence API Client — Phase 3
 * Connects the frontend to the local FastAPI /world endpoints via the Vite proxy.
 */

import {
  EarthquakesResponse,
  NaturalEventsResponse,
  DisastersResponse,
  NewsResponse,
} from '../types/intelligence';

export async function fetchEarthquakes(
  minMagnitude = 2.5,
  limit = 100,
  period = 'all_day'
): Promise<EarthquakesResponse | null> {
  try {
    const params = new URLSearchParams({
      min_magnitude: minMagnitude.toString(),
      limit: limit.toString(),
      period,
    });
    const res = await fetch(`/api/world/earthquakes?${params.toString()}`);
    if (!res.ok) return null;
    return (await res.json()) as EarthquakesResponse;
  } catch (err) {
    console.error('Failed to fetch earthquakes:', err);
    return null;
  }
}

export async function fetchNaturalEvents(days = 30, limit = 100): Promise<NaturalEventsResponse | null> {
  try {
    const params = new URLSearchParams({
      days: days.toString(),
      limit: limit.toString(),
    });
    const res = await fetch(`/api/world/events?${params.toString()}`);
    if (!res.ok) return null;
    return (await res.json()) as NaturalEventsResponse;
  } catch (err) {
    console.error('Failed to fetch natural events:', err);
    return null;
  }
}

export async function fetchDisasters(limit = 50, alertLevel?: string): Promise<DisastersResponse | null> {
  try {
    const params = new URLSearchParams({
      limit: limit.toString(),
    });
    if (alertLevel) {
      params.set('alert_level', alertLevel);
    }
    const res = await fetch(`/api/world/disasters?${params.toString()}`);
    if (!res.ok) return null;
    return (await res.json()) as DisastersResponse;
  } catch (err) {
    console.error('Failed to fetch disasters:', err);
    return null;
  }
}

export async function fetchWorldNews(limit = 30): Promise<NewsResponse | null> {
  try {
    const params = new URLSearchParams({
      limit: limit.toString(),
    });
    const res = await fetch(`/api/world/news?${params.toString()}`);
    if (!res.ok) return null;
    return (await res.json()) as NewsResponse;
  } catch (err) {
    console.error('Failed to fetch world news:', err);
    return null;
  }
}

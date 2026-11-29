import { useEffect, useState } from 'react';

/** Hash routes. Back/forward and refresh keep the user where they were. */
export type Route = 'today' | 'plan' | 'jobs' | 'test' | 'settings' | 'start';

const ROUTES: Route[] = ['today', 'plan', 'jobs', 'test', 'settings', 'start'];

export function parseRoute(hash: string): { route: Route; section: string } {
  const [head, ...rest] = hash.replace(/^#\/?/, '').split('/');
  const route = (ROUTES as string[]).includes(head) ? (head as Route) : 'today';
  return { route, section: rest.join('/') };
}

export function navigate(route: Route, section = ''): void {
  const next = `#/${route}${section ? `/${section}` : ''}`;
  if (window.location.hash !== next) window.location.hash = next;
}

export function useRoute(): { route: Route; section: string } {
  const [state, setState] = useState(() => parseRoute(window.location.hash));
  useEffect(() => {
    const onChange = () => setState(parseRoute(window.location.hash));
    window.addEventListener('hashchange', onChange);
    return () => window.removeEventListener('hashchange', onChange);
  }, []);
  return state;
}

/** Drafts survive refresh and switching screens (answers, onboarding form). Never throws. */
export function loadDraft<T>(key: string, fallback: T): T {
  try {
    const raw = sessionStorage.getItem(`sq:${key}`);
    return raw ? (JSON.parse(raw) as T) : fallback;
  } catch {
    return fallback;
  }
}

export function saveDraft(key: string, value: unknown): void {
  try {
    if (value === null || value === '') sessionStorage.removeItem(`sq:${key}`);
    else sessionStorage.setItem(`sq:${key}`, JSON.stringify(value));
  } catch {
    /* storage unavailable: drafts are a convenience only */
  }
}

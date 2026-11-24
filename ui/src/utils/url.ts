/**
 * Validates that an external link uses only http: or https: before rendering it in an anchor.
 */
export function safeExternalUrl(raw: string | undefined | null): string | null {
  if (!raw) return null;
  const trimmed = raw.trim();
  if (!trimmed) return null;
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol === 'http:' || parsed.protocol === 'https:') {
      return parsed.toString();
    }
    return null;
  } catch {
    return null;
  }
}

export function formatHours(hours: number, measured: boolean): string {
  const rounded = Math.round(hours * 10) / 10;
  const text = Number.isInteger(rounded) ? `${rounded}h` : `${rounded.toFixed(1)}h`;
  return measured ? text : `~${text}`;
}

export function formatMinutes(minutes: number, measured: boolean): string {
  const rounded = Math.max(1, Math.round(minutes));
  return measured ? `${rounded} min` : `~${rounded} min`;
}

export function formatShortDate(iso: string): string {
  if (!iso) return '';
  const d = new Date(iso.length === 10 ? `${iso}T00:00:00` : iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString(undefined, {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  });
}

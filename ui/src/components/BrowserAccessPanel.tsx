import { useEffect, useState } from 'react';
import { getBrowserAccess, setBrowserAccess, type BrowserAccess } from '../api/client';

const RISKS = [
  'Sidequest will open pages in your own Chrome, in a separate profile that only Sidequest uses. It never touches your personal profile, logins or passwords.',
  'Only public pages are opened (course, certificate and syllabus pages). It never signs in, solves CAPTCHAs or gets around paywalls. If a site blocks it, the page is skipped.',
  'Some sites forbid automated reading in their terms of use. You are responsible for how you use this. It is meant for your own personal learning, at a low rate, not for copying or reselling content.',
  'A Chrome window may open and close while your plan is being built. Opening a page runs that site’s scripts, as any browser visit does, so a hostile page could try to misbehave. Pages on private or local addresses are refused.',
  'The text it reads is sent to the AI you chose, only to pick and summarise learning resources.',
];

export function BrowserAccessPanel() {
  const [state, setState] = useState<BrowserAccess | null>(null);
  const [agree, setAgree] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getBrowserAccess().then(setState).catch(() => setError('Could not load this setting.'));
  }, []);

  async function save(accepted: boolean) {
    if (!state) return;
    try {
      setState(await setBrowserAccess(accepted, state.terms_version));
      setAgree(false);
      setError(null);
    } catch {
      setError('Could not save. Try again.');
    }
  }

  if (!state) return error ? <p className="text-sm text-danger">{error}</p> : null;
  return (
    <section aria-labelledby="browser-access-heading" className="space-y-3 rounded-lg border border-line bg-surface p-4">
      <h2 id="browser-access-heading" className="font-serif text-lg text-ink">Read hard-to-reach pages (optional)</h2>
      <p className="text-sm text-ink-muted">
        Some course and certificate sites block simple readers. With your permission, Sidequest can open them in real Chrome the way you would.
      </p>
      {!state.chrome_found && <p className="text-sm text-ink-muted">Google Chrome was not found on this computer, so this stays off.</p>}
      {state.enabled ? (
        <div className="space-y-2">
          <p className="text-sm text-ink">On. You accepted the terms below.</p>
          <button type="button" onClick={() => save(false)} className="rounded-md border border-line px-3 py-1.5 text-sm text-ink">Turn off</button>
        </div>
      ) : (
        state.chrome_found && (
          <div className="space-y-3">
            <details className="text-sm text-ink-muted" open>
              <summary className="cursor-pointer font-medium text-ink">Terms and risks (please read)</summary>
              <ul className="mt-2 list-disc space-y-1.5 pl-5">{RISKS.map((r) => <li key={r}>{r}</li>)}</ul>
            </details>
            <label className="flex items-start gap-2 text-sm text-ink">
              <input type="checkbox" checked={agree} onChange={(e) => setAgree(e.target.checked)} className="mt-1" />
              I have read the risks and allow Sidequest to use Chrome to read public pages for my own learning.
            </label>
            <button type="button" disabled={!agree} onClick={() => save(true)} className="rounded-md bg-ink px-3 py-1.5 text-sm text-surface disabled:opacity-40">Allow</button>
          </div>
        )
      )}
      {error && <p className="text-sm text-danger">{error}</p>}
    </section>
  );
}

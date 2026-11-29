import { useEffect, useState } from 'react';
import { getMarketCheck, type MarketCheck } from '../api/client';
import { Disclosure } from './Disclosure';

/** What the market check found for the target role: extra public postings read beyond the ones the person pasted. */
export function MarketNote() {
  const [check, setCheck] = useState<MarketCheck | null>(null);

  useEffect(() => {
    getMarketCheck().then(setCheck).catch(() => setCheck(null));
  }, []);

  if (!check) return null;
  if (check.postings === 0) {
    return (
      <p className="text-[13px] text-ink-muted">
        Market check: no more public postings for this role were found, so your plan uses the postings you gave.
      </p>
    );
  }
  return (
    <section
      className="bg-surface-muted border border-border border-l-[3px] border-l-field-cobalt p-4 rounded-[var(--radius-md)] text-sm text-ink space-y-2"
      aria-label="Market check"
    >
      <p className="type-h3 text-ink">
        We also read <span className="num-ui">{check.postings}</span> more public {check.postings === 1 ? 'posting' : 'postings'} for this role
      </p>
      <p className="text-[14px] leading-relaxed text-ink">
        A skill counts only when more than one posting asks for it.
        {check.added_skills.length > 0
          ? ` That adds ${check.added_skills.length} ${check.added_skills.length === 1 ? 'skill' : 'skills'} your own postings did not mention: ${check.added_skills.slice(0, 6).join(', ')}${check.added_skills.length > 6 ? ` and ${check.added_skills.length - 6} more` : ''}.`
          : ' They confirmed the skills your postings already listed.'}
      </p>
      <Disclosure label="Postings we read" count={check.sources.length}>
        <ul className="space-y-1.5 text-[13px] text-ink-muted mt-2">
          {check.sources.map((s) => (
            <li key={s.url}>
              <a
                href={s.url}
                target="_blank"
                rel="noopener noreferrer"
                className="underline underline-offset-2 hover:text-ink text-ink font-medium"
              >
                {s.title || s.url}
              </a>
              {s.company ? ` · ${s.company}` : ''}
            </li>
          ))}
        </ul>
      </Disclosure>
    </section>
  );
}

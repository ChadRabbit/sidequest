import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import {
  actOnProposal,
  addPosting,
  addWatchSource,
  createApplication,
  dismissAdvisory,
  extractAttemptFromJob,
  extractPositioningKitFromJob,
  generatePositioningKit,
  getAdvisories,
  getApplications,
  getDecodedPostings,
  getPositioningKit,
  getProgress,
  getRetrievalCard,
  getWatchBrief,
  getWatchSetup,
  getWatchSources,
  isJobEnvelope,
  runWatch,
  startModuleTestout,
  startStandingCheck,
  submitModuleTestoutAnswer,
  suggestWatchSources,
  toggleWatchSource,
  updateApplication,
} from '../src/api/client';
import type { Job } from '../src/api/types';
import {
  applicationStatusTone,
  gapTypeTone,
  proposalImpactTone,
  sourceTierTone,
} from '../src/components/tagTones';
import { formatHours, formatMinutes, safeExternalUrl } from '../src/utils/url';

interface RecordedCall {
  url: string;
  method: string;
  body: string | undefined;
}

function mockFetch(responses: Record<string, unknown>): RecordedCall[] {
  const calls: RecordedCall[] = [];
  globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = (init?.method ?? 'GET').toUpperCase();
    const body = typeof init?.body === 'string' ? init.body : undefined;
    calls.push({ url, method, body });

    const key = `${method} ${url}`;
    const payload = key in responses ? responses[key] : {};
    return new Response(JSON.stringify(payload), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });
  }) as typeof fetch;
  return calls;
}

describe('Wave 3 API client routes', () => {
  it('calls every insight endpoint with exact paths and payloads', async () => {
    const calls = mockFetch({
      'GET /api/postings/decoded': [],
      'GET /api/progress': [],
      'POST /api/modules/mod-1/testout': { block: { id: 'b1' } },
      'POST /api/modules/mod-1/testout/answer': { id: 'j1', kind: 'testout', status: 'queued' },
      'POST /api/standing': { module_ids: ['mod-1', 'mod-2'] },
      'GET /api/retrieval': null,
    });

    await getDecodedPostings();
    await getProgress();
    const startRes = await startModuleTestout('mod-1');
    assert.equal(startRes.block?.id, 'b1');
    const ansJob = await submitModuleTestoutAnswer('mod-1', 'My scenario response');
    assert.equal(ansJob.kind, 'testout');
    const standing = await startStandingCheck();
    assert.deepEqual(standing.module_ids, ['mod-1', 'mod-2']);
    const retrieval = await getRetrievalCard();
    assert.equal(retrieval, null);

    assert.equal(calls.length, 6);
    assert.equal(calls[3].method, 'POST');
    assert.equal(calls[3].url, '/api/modules/mod-1/testout/answer');
    assert.deepEqual(JSON.parse(calls[3].body ?? '{}'), { answer: 'My scenario response' });
  });

  it('calls every field watch endpoint with exact paths and payloads', async () => {
    const calls = mockFetch({
      'GET /api/watch/brief': { week_start: '2026-11-23', items: [], radar: [], message: 'Nothing changed', llm_calls: 0 },
      'POST /api/watch/run': { id: 'jw1', kind: 'watch', status: 'queued' },
      'GET /api/watch/sources': [],
      'POST /api/watch/sources': { id: 's1', kind: 'rss', tier: 'community', target: 'https://example.com/rss' },
      'PATCH /api/watch/sources/s1': { id: 's1', enabled: false },
      'POST /api/watch/suggest': [],
      'POST /api/proposals/p1': { id: 'p1', status: 'accepted' },
      'GET /api/watch/setup': { reddit_configured: false, telegram_login_available: false, telegram_session_present: false },
    });

    const brief = await getWatchBrief();
    assert.equal(brief?.message, 'Nothing changed');
    await runWatch(false);
    await runWatch(true);
    await getWatchSources();
    await addWatchSource({ kind: 'rss', tier: 'community', target: 'https://example.com/rss' });
    await toggleWatchSource('s1', false);
    await suggestWatchSources();
    await actOnProposal('p1', 'accept');
    const setup = await getWatchSetup();
    assert.equal(setup.reddit_configured, false);

    assert.deepEqual(JSON.parse(calls[1].body ?? '{}'), { force: false });
    assert.deepEqual(JSON.parse(calls[2].body ?? '{}'), { force: true });
    assert.deepEqual(JSON.parse(calls[5].body ?? '{}'), { enabled: false });
    assert.deepEqual(JSON.parse(calls[7].body ?? '{}'), { action: 'accept' });
  });

  it('calls every jobs, applications, advisories, and positioning endpoint', async () => {
    const calls = mockFetch({
      'GET /api/applications': [],
      'POST /api/applications': { id: 'app-1', posting_id: 'post-1', status: 'applied' },
      'PATCH /api/applications/app-1': { id: 'app-1', status: 'interview', topics: ['SQL'] },
      'GET /api/advisories': [],
      'POST /api/advisories/adv-1/dismiss': { id: 'adv-1', dismissed: true },
      'POST /api/postings': { id: 'post-2', text: 'Role text' },
      'POST /api/postings/post-2/positioning': { id: 'jp-1', kind: 'positioning', status: 'queued' },
      'GET /api/postings/post-2/positioning': { posting_id: 'post-2', resume_bullets: ['B1'], talking_points: [], words_to_use: [] },
    });

    await getApplications();
    await createApplication({ posting_id: 'post-1', status: 'applied' });
    await updateApplication('app-1', { status: 'interview', topics: ['SQL'] });
    await getAdvisories();
    await dismissAdvisory('adv-1');
    await addPosting({ text: 'Role text', title: 'Analyst' });
    await generatePositioningKit('post-2');
    const kit = await getPositioningKit('post-2');
    assert.deepEqual(kit?.resume_bullets, ['B1']);

    assert.equal(calls.length, 8);
    assert.deepEqual(JSON.parse(calls[2].body ?? '{}'), { status: 'interview', topics: ['SQL'] });
    assert.equal(calls[4].url, '/api/advisories/adv-1/dismiss');
  });
});

describe('Job result extractors and UI helpers', () => {
  it('extracts attempt and positioning kit from job results', () => {
    const testoutJob: Job = {
      id: 'j1',
      kind: 'testout',
      status: 'done',
      step: 'Done',
      progress: 1,
      error: '',
      payload: {},
      result: {
        attempt: {
          id: 'att-1',
          block_id: 'b-1',
          answer: 'ans',
          results: [{ criterion_id: 'c1', met: true, note: 'good' }],
          passed: true,
          feedback: 'Clear explanation.',
          model: 'fake',
          created_at: '2026-11-25T00:00:00Z',
        },
      },
      created_at: '2026-11-25T00:00:00Z',
      updated_at: '2026-11-25T00:00:00Z',
    };

    const attempt = extractAttemptFromJob(testoutJob);
    assert.equal(attempt?.passed, true);
    assert.equal(attempt?.id, 'att-1');
    assert.equal(isJobEnvelope(testoutJob), true);
    assert.equal(isJobEnvelope([]), false);

    const posJob: Job = {
      ...testoutJob,
      kind: 'positioning',
      result: {
        kit: {
          posting_id: 'p-1',
          resume_bullets: ['Led SQL migration'],
          talking_points: ['Discussed indexing trade-offs'],
          words_to_use: ['window functions'],
        },
      },
    };
    const kit = extractPositioningKitFromJob(posJob);
    assert.equal(kit?.posting_id, 'p-1');
    assert.deepEqual(kit?.words_to_use, ['window functions']);
  });

  it('enforces http/https-only external URLs and formats durations', () => {
    assert.equal(safeExternalUrl('https://www.reddit.com/prefs/apps'), 'https://www.reddit.com/prefs/apps');
    assert.equal(safeExternalUrl('javascript:alert(1)'), null);
    assert.equal(safeExternalUrl('file:///etc/passwd'), null);
    assert.equal(formatHours(3.5, true), '3.5h');
    assert.equal(formatHours(4, false), '~4h');
    assert.equal(formatMinutes(25, true), '25 min');
  });

  it('maps wave-3 status tones cleanly', () => {
    assert.equal(gapTypeTone('met'), 'sage');
    assert.equal(gapTypeTone('studyable'), 'sky');
    assert.equal(gapTypeTone('unproven_claim'), 'amber');
    assert.equal(gapTypeTone('gate'), 'rose');
    assert.equal(proposalImpactTone('hard'), 'rose');
    assert.equal(proposalImpactTone('replaces'), 'amber');
    assert.equal(sourceTierTone('official'), 'sky');
    assert.equal(sourceTierTone('community'), 'stone');
    assert.equal(applicationStatusTone('offer'), 'sage');
    assert.equal(applicationStatusTone('rejected'), 'rose');
  });
});

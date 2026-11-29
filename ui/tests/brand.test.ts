import assert from 'node:assert/strict';
import { describe, it, beforeEach } from 'node:test';
import React from 'react';
import { renderToString } from 'react-dom/server';

import { getTheme, setTheme, onThemeChange, type Theme } from '../src/lib/theme';
import { WaypointSeal } from '../src/components/brand/WaypointSeal';
import { Logo } from '../src/components/brand/Logo';
import { ProofStamp, type ProofTier } from '../src/components/brand/ProofStamp';
import { TrailPattern } from '../src/components/brand/TrailPattern';
import { ProofCard } from '../src/components/brand/ProofCard';
import { ThemeSwitch } from '../src/components/ThemeSwitch';

describe('Brand & Theme Foundation Unit Tests', () => {
  beforeEach(() => {
    // Setup mock DOM environment
    const storage = new Map<string, string>();
    const attributes = new Map<string, string>();
    const eventListeners: Record<string, ((e: unknown) => void)[]> = {};

    globalThis.localStorage = {
      getItem: (key: string) => storage.get(key) ?? null,
      setItem: (key: string, val: string) => { storage.set(key, val); },
      removeItem: (key: string) => { storage.delete(key); },
      clear: () => { storage.clear(); },
      key: (i: number) => Array.from(storage.keys())[i] ?? null,
      length: storage.size,
    };

    globalThis.document = {
      documentElement: {
        setAttribute: (attr: string, val: string) => { attributes.set(attr, val); },
        removeAttribute: (attr: string) => { attributes.delete(attr); },
        getAttribute: (attr: string) => attributes.get(attr) ?? null,
      },
    } as unknown as Document;

    globalThis.window = {
      addEventListener: (type: string, listener: (e: unknown) => void) => {
        eventListeners[type] = eventListeners[type] || [];
        eventListeners[type].push(listener);
      },
      removeEventListener: (type: string, listener: (e: unknown) => void) => {
        if (!eventListeners[type]) return;
        eventListeners[type] = eventListeners[type].filter((l) => l !== listener);
      },
      dispatchEvent: (event: unknown) => {
        const customEv = event as { type: string };
        const list = eventListeners[customEv.type] || [];
        for (const l of list) l(event);
        return true;
      },
    } as unknown as Window & typeof globalThis;

    globalThis.CustomEvent = class MockCustomEvent<T> {
      type: string;
      detail: T;
      constructor(type: string, init?: { detail?: T }) {
        this.type = type;
        this.detail = init?.detail as T;
      }
    } as unknown as typeof CustomEvent;
  });

  describe('Theme plumbing (lib/theme.ts)', () => {
    it('defaults to system theme when storage is empty', () => {
      assert.equal(getTheme(), 'system');
    });

    it('sets and persists light theme with data-theme attribute', () => {
      let firedTheme: Theme | null = null;
      const unsubscribe = onThemeChange((t) => { firedTheme = t; });

      setTheme('light');
      assert.equal(localStorage.getItem('sidequest-theme'), 'light');
      assert.equal(document.documentElement.getAttribute('data-theme'), 'light');
      assert.equal(firedTheme, 'light');
      unsubscribe();
    });

    it('sets and persists dark theme with data-theme attribute', () => {
      setTheme('dark');
      assert.equal(localStorage.getItem('sidequest-theme'), 'dark');
      assert.equal(document.documentElement.getAttribute('data-theme'), 'dark');
      assert.equal(getTheme(), 'dark');
    });

    it('removes data-theme and storage key when set to system', () => {
      setTheme('dark');
      assert.equal(document.documentElement.getAttribute('data-theme'), 'dark');
      setTheme('system');
      assert.equal(localStorage.getItem('sidequest-theme'), null);
      assert.equal(document.documentElement.getAttribute('data-theme'), null);
      assert.equal(getTheme(), 'system');
    });

    it('updates DOM even when localStorage throws an exception', () => {
      globalThis.localStorage.setItem = () => {
        throw new Error('Storage access denied');
      };
      setTheme('dark');
      assert.equal(document.documentElement.getAttribute('data-theme'), 'dark');
    });
  });

  describe('WaypointSeal component', () => {
    it('renders upcoming numeral with explicit text-[#161A18] for dark-mode contrast', () => {
      const html = renderToString(React.createElement(WaypointSeal, { state: 'upcoming', index: 3 }));
      assert.match(html, /text-\[#161A18\]/);
      assert.match(html, /num-ui/);
      assert.match(html, />3<\/span>/);
      assert.doesNotMatch(html, /text-ink/);
    });

    it('renders done node with checkmark', () => {
      const html = renderToString(React.createElement(WaypointSeal, { state: 'done' }));
      assert.match(html, /#123A30/);
      assert.match(html, /#F6F2E9/);
    });

    it('renders active node with vermilion beacon', () => {
      const html = renderToString(React.createElement(WaypointSeal, { state: 'active' }));
      assert.match(html, /#B83812/);
      assert.match(html, /#FFFDF9/);
    });
  });

  describe('Logo component', () => {
    it('renders 32x32 SVG mark with beacon and without origin-center in JSX', () => {
      const html = renderToString(React.createElement(Logo, { size: 32 }));
      assert.match(html, /sq-logo-beacon/);
      assert.doesNotMatch(html, /origin-center/);
      assert.match(html, /#123A30/);
      assert.match(html, /#FF7A45/);
    });

    it('renders wordmark when withWordmark is true', () => {
      const html = renderToString(React.createElement(Logo, { size: 32, withWordmark: true }));
      assert.match(html, /Sidequest/);
      assert.match(html, /font-display/);
    });
  });

  describe('ProofStamp component', () => {
    const tiers: ProofTier[] = ['self-assessed', 'self-check', 'defended', 'artifact-backed'];

    it('renders all 4 tiers with valid sentence-case labels', () => {
      for (const tier of tiers) {
        const html = renderToString(React.createElement(ProofStamp, { tier }));
        if (tier === 'self-assessed') assert.match(html, /Self-assessed/);
        if (tier === 'self-check') assert.match(html, /Self-check/);
        if (tier === 'defended') assert.match(html, /Defended/);
        if (tier === 'artifact-backed') assert.match(html, /Artifact-backed/);
      }
    });

    it('applies anim-stamp-thump only when animated is true', () => {
      const staticHtml = renderToString(React.createElement(ProofStamp, { tier: 'defended', animated: false }));
      assert.doesNotMatch(staticHtml, /anim-stamp-thump/);

      const animHtml = renderToString(React.createElement(ProofStamp, { tier: 'defended', animated: true }));
      assert.match(animHtml, /anim-stamp-thump/);
    });
  });

  describe('TrailPattern component', () => {
    it('renders waypoints variant', () => {
      const html = renderToString(React.createElement(TrailPattern, { variant: 'waypoints', tone: 'ochre' }));
      assert.match(html, /viewBox="0 0 240 120"/);
      assert.match(html, /#B83812/);
    });

    it('renders contours variant', () => {
      const html = renderToString(React.createElement(TrailPattern, { variant: 'contours', tone: 'pine' }));
      assert.match(html, /viewBox="0 0 380 280"/);
      assert.match(html, /#1E5446/);
    });
  });

  describe('ProofCard component', () => {
    it('renders modal enter animation and sentence-case title', () => {
      const html = renderToString(
        React.createElement(ProofCard, {
          open: true,
          onClose: () => {},
          mode: 'proof',
          skillName: 'System Architecture',
          tier: 'defended',
          dateLabel: 'Nov 29, 2026',
        })
      );
      assert.match(html, /anim-modal-enter/);
      assert.doesNotMatch(html, /transition-all/);
      assert.match(html, /Proof passport export/);
      assert.match(html, /Copy as image/);
      assert.match(html, /Download PNG/);
    });

    it('returns null when open is false', () => {
      const html = renderToString(
        React.createElement(ProofCard, {
          open: false,
          onClose: () => {},
          mode: 'proof',
          skillName: 'System Architecture',
          tier: 'defended',
          dateLabel: 'Nov 29, 2026',
        })
      );
      assert.equal(html, '');
    });
  });

  describe('ThemeSwitch component', () => {
    it('renders radio buttons with cursor-pointer and no transition-all', () => {
      const html = renderToString(React.createElement(ThemeSwitch, {}));
      assert.match(html, /role="radiogroup"/);
      assert.match(html, /cursor-pointer/);
      assert.doesNotMatch(html, /transition-all/);
    });
  });
});

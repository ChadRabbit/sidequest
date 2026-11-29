import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import React from 'react';
import { renderToString } from 'react-dom/server';
import fs from 'node:fs';
import path from 'node:path';

import { DirectionCard } from '../src/components/DirectionCard';
import type { Direction } from '../src/api/types';

describe('First Screens Brand & Guardrails Unit Tests', () => {
  it('DirectionCard renders with Field Passport typography and buttons', () => {
    const mockDirection: Direction = {
      role: 'Staff Platform Engineer',
      seniority: 'senior',
      why_it_fits: 'Strong background in cloud architecture and distributed systems.',
      day_to_day: 'Design internal developer platforms and scale Kubernetes infrastructure.',
      typical_skills: ['Kubernetes', 'Go', 'Terraform', 'Observability'],
      sample_posting: 'https://example.com/posting',
    };

    const html = renderToString(
      React.createElement(DirectionCard, {
        direction: mockDirection,
        disabled: false,
        onChoose: () => {},
      })
    );

    assert.ok(html.includes('Staff Platform Engineer'), 'Renders direction role');
    assert.ok(html.includes('type-h3'), 'Uses .type-h3 for role title');
    assert.ok(html.includes('Senior'), 'Renders seniority label');
    assert.ok(html.includes('Strong background in cloud architecture'), 'Renders why it fits');
    assert.ok(html.includes('Day to day'), 'Renders day to day section');
    assert.ok(html.includes('Kubernetes'), 'Renders typical skills');
    assert.ok(html.includes('Choose this direction'), 'Renders primary CTA button');
    assert.ok(html.includes('btn-primary'), 'Applies btn-primary class to action');
  });

  it('Verifies hard bans across all Phase 1 Pod 1 owned files', () => {
    const podFiles = [
      'src/views/SetupView.tsx',
      'src/views/OnboardingView.tsx',
      'src/components/JobProgress.tsx',
      'src/components/ProviderRolesPanel.tsx',
      'src/components/MarketNote.tsx',
      'src/components/DirectionCard.tsx',
    ];

    const forbiddenPatterns = [
      { name: 'Gradients', regex: /bg-gradient|linear-gradient/i },
      { name: 'Backdrop blur/glass', regex: /backdrop-blur|backdrop-filter/i },
      { name: 'Drop shadow glow', regex: /shadow-glow|glow-/i },
      { name: 'Uppercase tracked headers', regex: /uppercase\s+tracking-widest/i },
      { name: 'Emoji characters', regex: /[\u{1F300}-\u{1F9FF}\u{2600}-\u{26FF}\u{2700}-\u{27BF}]/u },
    ];

    for (const file of podFiles) {
      const fullPath = path.resolve(process.cwd(), file);
      const content = fs.readFileSync(fullPath, 'utf8');

      for (const { name, regex } of forbiddenPatterns) {
        const match = regex.exec(content);
        assert.equal(
          match,
          null,
          `File ${file} violates hard ban: ${name} (matched "${match?.[0]}")`
        );
      }
    }
  });

  it('Verifies exact contract copy in SetupView and OnboardingView', () => {
    const setupContent = fs.readFileSync(path.resolve(process.cwd(), 'src/views/SetupView.tsx'), 'utf8');
    const onboardingContent = fs.readFileSync(path.resolve(process.cwd(), 'src/views/OnboardingView.tsx'), 'utf8');

    // SetupView contract headlines & microcopy
    assert.ok(setupContent.includes('Turn job gaps into proof.'), 'SetupView has contract headline');
    assert.ok(setupContent.includes('Drop your resume and target roles.'), 'SetupView has contract subcopy');
    assert.ok(setupContent.includes('Runs 100% locally on your machine'), 'SetupView has local run guarantee');
    assert.ok(setupContent.includes('Pick your AI provider'), 'SetupView has provider selection headline');
    assert.ok(setupContent.includes('Connect and start trail'), 'SetupView has primary CTA label');

    // OnboardingView contract headlines
    assert.ok(onboardingContent.includes('Chart your route.'), 'OnboardingView Step 1 headline');
    assert.ok(onboardingContent.includes('Check your gear.'), 'OnboardingView Step 2 headline');
    assert.ok(onboardingContent.includes('Map my skill gaps'), 'OnboardingView Step 1 primary CTA');
    assert.ok(onboardingContent.includes('Build my learning trail'), 'OnboardingView Step 2 primary CTA');
    assert.ok(onboardingContent.includes('Where you are'), 'OnboardingView Card 1 title');
    assert.ok(onboardingContent.includes('Where you want to go'), 'OnboardingView Card 2 title');
  });

  it('Verifies Round 2 bugfixes and contract compliance across first-screen components', () => {
    const jobProgressContent = fs.readFileSync(path.resolve(process.cwd(), 'src/components/JobProgress.tsx'), 'utf8');
    const marketNoteContent = fs.readFileSync(path.resolve(process.cwd(), 'src/components/MarketNote.tsx'), 'utf8');
    const setupContent = fs.readFileSync(path.resolve(process.cwd(), 'src/views/SetupView.tsx'), 'utf8');
    const onboardingContent = fs.readFileSync(path.resolve(process.cwd(), 'src/views/OnboardingView.tsx'), 'utf8');

    // 1. MarketNote only uses border-l-field-cobalt, NOT border-field-cobalt
    assert.ok(marketNoteContent.includes('border-l-field-cobalt'), 'MarketNote uses border-l-field-cobalt');
    assert.ok(!marketNoteContent.includes('border-field-cobalt border-y'), 'MarketNote does not set 4-side cobalt border');

    // 2. JobProgress and OnboardingView do not use transition-all on progress bars
    assert.ok(!jobProgressContent.includes('transition-all'), 'JobProgress eliminates transition-all');
    assert.ok(jobProgressContent.includes('scaleX('), 'JobProgress uses scaleX transform for progress fill');

    // 3. No negative margins causing horizontal overflow on framing bands
    assert.ok(!jobProgressContent.includes('-mx-4'), 'JobProgress has no negative margins on top status band');
    assert.ok(!onboardingContent.includes('-mx-4'), 'OnboardingView has no negative margins on framing bands');

    // 4. SetupView artifact-backed stamp has visible contrast outline on pine
    assert.ok(setupContent.includes('!border-[#2B6A5A] !bg-[#1A4D40]'), 'SetupView gives artifact-backed stamp high contrast on pine');

    // 5. SetupView primary CTA is full-width on welcome screen
    assert.ok(setupContent.includes("canLeave ? 'w-full sm:w-auto' : 'w-full'"), 'SetupView primary CTA is w-full when not in settings');

    // 6. OnboardingView Step 2 does not label level 2 as self-check
    assert.ok(!onboardingContent.includes('tier="self-check"'), 'OnboardingView does not mislabel level 2 as self-check');
  });
});

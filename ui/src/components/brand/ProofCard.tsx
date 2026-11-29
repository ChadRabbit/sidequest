import React, { useEffect, useRef, useState, useCallback } from 'react';
import type { ProofTier } from './ProofStamp';

export type VerdictOutcome = 'pass' | 'partial' | 'miss';

export interface ProofCardProps {
  open: boolean;
  onClose: () => void;
  mode: 'proof' | 'skill-test';
  skillName: string;
  tier: Extract<ProofTier, 'defended' | 'artifact-backed'>;
  targetRole?: string;
  dateLabel: string; // e.g. "Nov 29, 2026"
  // mode === "skill-test"
  score?: number; // 0..100
  verdicts?: VerdictOutcome[]; // up to 20 items
  // mode === "proof"
  blocksPassed?: number;
  blocksTotal?: number;
}

export const ProofCard: React.FC<ProofCardProps> = ({
  open,
  onClose,
  mode,
  skillName,
  tier,
  targetRole,
  dateLabel,
  score,
  verdicts = [],
  blocksPassed,
  blocksTotal,
}) => {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const [copyStatus, setCopyStatus] = useState<string>('');

  const drawCard = useCallback(async () => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    if (document.fonts) {
      try {
        await Promise.allSettled([
          document.fonts.load('800 64px "Bricolage Grotesque"'),
          document.fonts.load('800 30px "Bricolage Grotesque"'),
          document.fonts.load('600 84px "IBM Plex Sans"'),
          document.fonts.load('600 56px "IBM Plex Sans"'),
          document.fonts.load('600 22px "IBM Plex Sans"'),
          document.fonts.load('500 32px "IBM Plex Sans"'),
          document.fonts.load('500 20px "IBM Plex Sans"'),
          document.fonts.load('500 18px "IBM Plex Sans"'),
          document.fonts.load('400 18px "IBM Plex Sans"'),
        ]);
        await document.fonts.ready;
      } catch {
        // Fallback if fonts.ready fails
      }
    }

    const width = 1200;
    const height = 630;

    // Helper for rounded rectangle
    const drawRoundRect = (
      x: number,
      y: number,
      w: number,
      h: number,
      r: number,
      fill?: string,
      stroke?: string,
      strokeWidth?: number,
    ) => {
      ctx.beginPath();
      if (typeof ctx.roundRect === 'function') {
        ctx.roundRect(x, y, w, h, r);
      } else {
        ctx.moveTo(x + r, y);
        ctx.lineTo(x + w - r, y);
        ctx.quadraticCurveTo(x + w, y, x + w, y + r);
        ctx.lineTo(x + w, y + h - r);
        ctx.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
        ctx.lineTo(x + r, y + h);
        ctx.quadraticCurveTo(x, y + h, x, y + h - r);
        ctx.lineTo(x, y + r);
        ctx.quadraticCurveTo(x, y, x + r, y);
      }
      ctx.closePath();
      if (fill) {
        ctx.fillStyle = fill;
        ctx.fill();
      }
      if (stroke) {
        ctx.strokeStyle = stroke;
        ctx.lineWidth = strokeWidth || 1;
        ctx.stroke();
      }
    };

    // 1. Full-bleed Forest Pine background (#123A30)
    ctx.fillStyle = '#123A30';
    ctx.fillRect(0, 0, width, height);

    // 24px inset hairline frame (#265D4E, lineWidth 2, 1152x582)
    ctx.strokeStyle = '#265D4E';
    ctx.lineWidth = 2;
    ctx.strokeRect(24, 24, 1152, 582);

    // 2. Right-side flat topographic contour curves (#1D5446, lineWidth 2, clipped inside frame, strictly behind x >= 720)
    ctx.save();
    ctx.beginPath();
    ctx.rect(720, 24, 1176 - 720, 582);
    ctx.clip();

    ctx.strokeStyle = '#1D5446';
    ctx.lineWidth = 2;
    ctx.lineCap = 'round';

    ctx.beginPath();
    ctx.moveTo(740, 606);
    ctx.bezierCurveTo(790, 480, 890, 420, 1020, 440);
    ctx.bezierCurveTo(1110, 450, 1150, 360, 1176, 340);
    ctx.stroke();

    ctx.beginPath();
    ctx.moveTo(810, 606);
    ctx.bezierCurveTo(850, 510, 930, 470, 1040, 485);
    ctx.bezierCurveTo(1120, 495, 1150, 420, 1176, 410);
    ctx.stroke();

    ctx.beginPath();
    ctx.moveTo(880, 606);
    ctx.bezierCurveTo(920, 540, 980, 510, 1070, 520);
    ctx.bezierCurveTo(1130, 525, 1160, 470, 1176, 460);
    ctx.stroke();

    ctx.beginPath();
    ctx.moveTo(720, 490);
    ctx.bezierCurveTo(780, 360, 880, 310, 1010, 340);
    ctx.bezierCurveTo(1100, 360, 1150, 260, 1176, 240);
    ctx.stroke();

    ctx.beginPath();
    ctx.moveTo(720, 380);
    ctx.bezierCurveTo(800, 240, 920, 200, 1040, 230);
    ctx.bezierCurveTo(1120, 250, 1150, 160, 1176, 140);
    ctx.stroke();

    ctx.beginPath();
    ctx.moveTo(720, 250);
    ctx.bezierCurveTo(820, 140, 950, 100, 1070, 130);
    ctx.bezierCurveTo(1130, 150, 1160, 80, 1176, 60);
    ctx.stroke();
    ctx.restore();

    // 3. Top-left (x: 64, y: 56): Drawn 44x44 Switchback Logo Mark + "Sidequest" wordmark (Bricolage Grotesque 800, 30px, #F6F2E9)
    ctx.save();
    ctx.translate(64, 56);
    // Draw 44x44 logo tile
    drawRoundRect(0, 0, 44, 44, 9, '#123A30', '#265D4E', 1.5);
    // Scale 32x32 mark path into 44x44
    const s = 44 / 32;
    ctx.scale(s, s);

    // Continuous S-trail
    ctx.beginPath();
    ctx.moveTo(8.5, 23);
    ctx.lineTo(19, 23);
    ctx.arc(19, 19.5, 3.5, Math.PI / 2, -Math.PI / 2, true);
    ctx.lineTo(13, 16);
    ctx.arc(13, 12.5, 3.5, Math.PI / 2, -Math.PI / 2, false);
    ctx.lineTo(21.5, 9);
    ctx.strokeStyle = '#F6F2E9';
    ctx.lineWidth = 2.5;
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    ctx.stroke();

    // Start circle
    ctx.beginPath();
    ctx.arc(8.5, 23, 2.75, 0, Math.PI * 2);
    ctx.fillStyle = '#F6F2E9';
    ctx.fill();

    // Destination beacon diamond
    ctx.beginPath();
    ctx.moveTo(23.5, 5.2);
    ctx.lineTo(27.3, 9);
    ctx.lineTo(23.5, 12.8);
    ctx.lineTo(19.7, 9);
    ctx.closePath();
    ctx.fillStyle = '#FF7A45';
    ctx.fill();
    ctx.restore();

    // Wordmark
    ctx.fillStyle = '#F6F2E9';
    ctx.font = '800 30px "Bricolage Grotesque", system-ui, sans-serif';
    ctx.textBaseline = 'middle';
    ctx.fillText('Sidequest', 64 + 44 + 14, 56 + 22);

    // 4. Top-right (x: 1136 right-aligned, y: 78): Date + "Verified locally" pill (#1D5446 fill, #BBD3C9 18px IBM Plex Sans 500)
    ctx.font = '500 18px "IBM Plex Sans", system-ui, sans-serif';
    const pillText = `${dateLabel}  ·  Verified locally`;
    const pillTextMetrics = ctx.measureText(pillText);
    const pillW = pillTextMetrics.width + 32;
    const pillH = 38;
    const pillX = 1136 - pillW;
    const pillY = 56;
    drawRoundRect(pillX, pillY, pillW, pillH, 8, '#1D5446');
    ctx.fillStyle = '#BBD3C9';
    ctx.textBaseline = 'middle';
    ctx.textAlign = 'left';
    ctx.fillText(pillText, pillX + 16, pillY + pillH / 2);

    // 5. Center-left (x: 64, y: 240, maxWidth: 680): Skill title (Bricolage Grotesque 800, 64px, #F6F2E9, wraps max 2 lines)
    ctx.fillStyle = '#F6F2E9';
    ctx.font = '800 64px "Bricolage Grotesque", system-ui, sans-serif';
    ctx.textBaseline = 'top';
    ctx.textAlign = 'left';

    const words = skillName.split(' ');
    const maxLines = 2;
    const maxWidth = 680;
    const lineHeight = 72;
    const lines: string[] = [];
    let currentLine = '';

    for (let i = 0; i < words.length; i++) {
      const testLine = currentLine ? `${currentLine} ${words[i]}` : words[i];
      const testWidth = ctx.measureText(testLine).width;
      if (testWidth > maxWidth && currentLine) {
        lines.push(currentLine);
        currentLine = words[i];
        if (lines.length === maxLines - 1) {
          // Last allowed line: check if remaining words fit or need ellipsis
          const remaining = words.slice(i).join(' ');
          if (ctx.measureText(remaining).width <= maxWidth) {
            currentLine = remaining;
          } else {
            let truncated = remaining;
            while (truncated.length > 0 && ctx.measureText(`${truncated}...`).width > maxWidth) {
              truncated = truncated.slice(0, -1);
            }
            currentLine = `${truncated.trim()}...`;
          }
          break;
        }
      } else {
        currentLine = testLine;
      }
    }
    if (currentLine && lines.length < maxLines) {
      lines.push(currentLine);
    }

    lines.forEach((line, idx) => {
      ctx.fillText(line, 64, 210 + idx * lineHeight);
    });

    // 6. Stamp bar (x: 64, y: 360): Large flat pill (height: 54px, rx: 10)
    // for defended: #D3E6F2 fill + #113B57 ink ("Defended")
    // for artifact-backed: #F2C14E Ochre fill + #161A18 ink + #B83812 diamond pip ("Artifact-backed")
    const stampY = 360;
    const stampH = 54;
    const isArtifact = tier === 'artifact-backed';
    const stampBg = isArtifact ? '#F2C14E' : '#D3E6F2';
    const stampInk = isArtifact ? '#161A18' : '#113B57';
    const stampLabel = isArtifact ? 'Artifact-backed' : 'Defended';

    ctx.font = '600 22px "IBM Plex Sans", system-ui, sans-serif';
    const stampTextW = ctx.measureText(stampLabel).width;
    const stampPadX = 22;
    const pipSpace = isArtifact ? 28 : 28;
    const stampW = stampTextW + stampPadX * 2 + pipSpace;

    drawRoundRect(64, stampY, stampW, stampH, 10, stampBg);

    // Pip / Icon
    ctx.save();
    ctx.translate(64 + stampPadX + 8, stampY + stampH / 2);
    if (isArtifact) {
      // Vermilion diamond pip (#B83812)
      ctx.beginPath();
      ctx.moveTo(0, -9);
      ctx.lineTo(9, 0);
      ctx.lineTo(0, 9);
      ctx.lineTo(-9, 0);
      ctx.closePath();
      ctx.fillStyle = '#B83812';
      ctx.fill();
    } else {
      // Shielded check pip
      ctx.beginPath();
      ctx.moveTo(0, -9);
      ctx.lineTo(8, -5);
      ctx.lineTo(8, 2);
      ctx.bezierCurveTo(8, 6, 4, 9, 0, 10);
      ctx.bezierCurveTo(-4, 9, -8, 6, -8, 2);
      ctx.lineTo(-8, -5);
      ctx.closePath();
      ctx.fillStyle = stampInk;
      ctx.fill();

      // White check inside shield
      ctx.beginPath();
      ctx.moveTo(-3, 0);
      ctx.lineTo(-1, 2.5);
      ctx.lineTo(3.5, -2.5);
      ctx.strokeStyle = '#D3E6F2';
      ctx.lineWidth = 1.5;
      ctx.lineCap = 'round';
      ctx.lineJoin = 'round';
      ctx.stroke();
    }
    ctx.restore();

    // Stamp text
    ctx.fillStyle = stampInk;
    ctx.textBaseline = 'middle';
    ctx.textAlign = 'left';
    ctx.fillText(stampLabel, 64 + stampPadX + pipSpace, stampY + stampH / 2);

    // 7. Right data panel (x: 820, y: 210, width: 316)
    const panelX = 820;
    const panelY = 210;

    if (mode === 'skill-test') {
      const displayScore = score !== undefined ? score : 0;
      // Big score: IBM Plex Sans 600, 84px, #F6F2E9
      ctx.font = '600 84px "IBM Plex Sans", system-ui, sans-serif';
      ctx.fillStyle = '#F6F2E9';
      ctx.textBaseline = 'top';
      ctx.textAlign = 'left';
      ctx.fillText(`${displayScore}`, panelX, panelY);

      const scoreW = ctx.measureText(`${displayScore}`).width;
      // / 100 in 32px #BBD3C9
      ctx.font = '500 32px "IBM Plex Sans", system-ui, sans-serif';
      ctx.fillStyle = '#BBD3C9';
      ctx.fillText('/ 100', panelX + scoreW + 12, panelY + 44);

      // Label
      ctx.font = '500 16px "IBM Plex Sans", system-ui, sans-serif';
      ctx.fillStyle = '#BBD3C9';
      ctx.fillText('Verified skill test score', panelX, panelY + 98);

      // 20 flat colour-coded verdict squares (12x12, 4px gap) drawn underneath
      // 20 * 12 + 19 * 4 = 316px wide!
      const verdictY = panelY + 130;
      const tileSize = 12;
      const tileGap = 4;

      for (let i = 0; i < 20; i++) {
        const tx = panelX + i * (tileSize + tileGap);
        if (i < verdicts.length) {
          const v = verdicts[i];
          const tileColor =
            v === 'pass'
              ? '#4ADE80'
              : v === 'partial'
                ? '#F2C14E'
                : '#F47240';
          drawRoundRect(tx, verdictY, tileSize, tileSize, 2, tileColor);
        } else {
          // Unfilled slot with neutral contour tone
          drawRoundRect(tx, verdictY, tileSize, tileSize, 2, '#1D5446');
        }
      }
    } else {
      // mode === 'proof'
      const passed = blocksPassed ?? 0;
      const total = blocksTotal ?? (blocksPassed !== undefined ? blocksPassed : 0);

      ctx.font = '600 56px "IBM Plex Sans", system-ui, sans-serif';
      ctx.fillStyle = '#F6F2E9';
      ctx.textBaseline = 'top';
      ctx.textAlign = 'left';
      ctx.fillText(`${passed} / ${total}`, panelX, panelY + 10);

      ctx.font = '500 20px "IBM Plex Sans", system-ui, sans-serif';
      ctx.fillStyle = '#BBD3C9';
      ctx.fillText('applied checks passed', panelX, panelY + 76);

      // Horizontal waypoint trail
      const trailY = panelY + 128;
      const trailW = 260;
      ctx.beginPath();
      ctx.moveTo(panelX + 12, trailY);
      ctx.lineTo(panelX + trailW - 12, trailY);
      ctx.strokeStyle = '#265D4E';
      ctx.lineWidth = 3;
      ctx.stroke();

      const numNodes = Math.max(4, total);
      for (let i = 0; i < numNodes; i++) {
        const nx = panelX + 12 + (i * (trailW - 24)) / (numNodes - 1);
        const isPassed = total > 0 && i < passed;
        drawRoundRect(
          nx - 7,
          trailY - 7,
          14,
          14,
          7,
          isPassed ? '#F2C14E' : '#1D5446',
          isPassed ? '#161A18' : '#265D4E',
          1.5,
        );
      }
    }

    // 8. Bottom footer (x: 64, y: 556)
    // Left: Target: {targetRole} in 20px #F6F2E9 (sentence case, max width guarded against overlap)
    ctx.textBaseline = 'bottom';
    ctx.textAlign = 'left';
    ctx.font = '500 20px "IBM Plex Sans", system-ui, sans-serif';
    ctx.fillStyle = '#F6F2E9';
    const roleText = targetRole ? `Target: ${targetRole}` : 'Sidequest verified proof';
    ctx.fillText(roleText, 64, 574, 780);

    // Right: "Sidequest · open source" in 18px #BBD3C9
    ctx.textAlign = 'right';
    ctx.font = '400 18px "IBM Plex Sans", system-ui, sans-serif';
    ctx.fillStyle = '#BBD3C9';
    ctx.fillText('Sidequest · open source', 1136, 574);
  }, [mode, skillName, tier, targetRole, dateLabel, score, verdicts, blocksPassed, blocksTotal]);

  useEffect(() => {
    if (open) {
      // Allow DOM to mount canvas before drawing
      const timer = setTimeout(() => {
        drawCard();
      }, 50);
      return () => clearTimeout(timer);
    }
  }, [open, drawCard]);

  useEffect(() => {
    if (!open) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        onClose();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  const handleCopy = async () => {
    const canvas = canvasRef.current;
    if (!canvas) return;

    try {
      canvas.toBlob(async (blob) => {
        if (!blob) {
          setCopyStatus('Clipboard unavailable — use Download PNG');
          setTimeout(() => setCopyStatus(''), 3000);
          return;
        }
        try {
          if (navigator.clipboard && 'write' in navigator.clipboard && typeof window.ClipboardItem !== 'undefined') {
            await navigator.clipboard.write([
              new ClipboardItem({ 'image/png': blob }),
            ]);
            setCopyStatus('Copied PNG to clipboard');
            setTimeout(() => setCopyStatus(''), 3000);
          } else {
            setCopyStatus('Clipboard unavailable — use Download PNG');
            setTimeout(() => setCopyStatus(''), 3000);
          }
        } catch {
          setCopyStatus('Clipboard unavailable — use Download PNG');
          setTimeout(() => setCopyStatus(''), 3000);
        }
      }, 'image/png');
    } catch {
      setCopyStatus('Clipboard unavailable — use Download PNG');
      setTimeout(() => setCopyStatus(''), 3000);
    }
  };

  const handleDownload = () => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const slug = skillName
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '-')
      .replace(/(^-|-$)/g, '');
    const url = canvas.toDataURL('image/png');
    const a = document.createElement('a');
    a.href = url;
    a.download = `sidequest-proof-${slug || 'card'}.png`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4 sm:p-6 bg-[#121614]/60"
      role="dialog"
      aria-modal="true"
      aria-labelledby="proof-card-title"
      onClick={(e) => {
        if (e.target === e.currentTarget) {
          onClose();
        }
      }}
    >
      <div className="relative w-full max-w-[880px] bg-surface rounded-[var(--radius-lg)] border border-border p-6 flex flex-col gap-5 overflow-hidden anim-modal-enter">
        {/* Header */}
        <div className="flex items-center justify-between gap-4">
          <div>
            <h2 id="proof-card-title" className="type-h3 text-ink">
              Proof passport export
            </h2>
            <p className="text-sm text-ink-muted mt-0.5">
              1200×630 high-resolution proof card ready to share.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="text-ink-muted hover:text-ink text-sm font-medium px-2.5 py-1.5 rounded-[var(--radius-sm)] border border-border hover:border-border-strong transition-colors cursor-pointer"
          >
            Close
          </button>
        </div>

        {/* Live Canvas Preview */}
        <div className="w-full overflow-hidden rounded-[var(--radius-md)] border border-border-strong bg-field-pine">
          <canvas
            ref={canvasRef}
            width={1200}
            height={630}
            className="w-full h-auto aspect-[1200/630] block select-none"
            aria-label={`Proof card for ${skillName}`}
          />
        </div>

        {/* Action Controls */}
        <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
          <div className="text-sm text-ink-muted min-h-[20px]">
            {copyStatus ? (
              <span className="font-medium text-ink">{copyStatus}</span>
            ) : (
              <span>Client-side rendered PNG with bundled offline fonts.</span>
            )}
          </div>
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={handleCopy}
              className="btn-secondary"
            >
              Copy as image
            </button>
            <button
              type="button"
              onClick={handleDownload}
              className="btn-primary"
            >
              Download PNG
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};

export default ProofCard;

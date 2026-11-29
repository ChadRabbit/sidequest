import React from 'react';

export interface TrailPatternProps {
  variant: 'contours' | 'waypoints';
  tone: 'pine' | 'ochre' | 'cobalt';
  className?: string;
}

export const TrailPattern: React.FC<TrailPatternProps> = ({
  variant,
  tone,
  className = '',
}) => {
  // Line & accent strokes per tone
  const colors = {
    pine: {
      line: '#1E5446',
      accent: '#265D4E',
      ink: '#F6F2E9',
      highlight: '#FF7A45',
    },
    ochre: {
      line: '#D4A12D',
      accent: '#161A18',
      ink: '#161A18',
      highlight: '#B83812',
    },
    cobalt: {
      line: '#286285',
      accent: '#3878A0',
      ink: '#F6F2E9',
      highlight: '#FF7A45',
    },
  }[tone];

  if (variant === 'waypoints') {
    return (
      <svg
        viewBox="0 0 240 120"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
        className={`pointer-events-none select-none ${className}`}
        aria-hidden="true"
      >
        {/* Subtle contour guide lines in background */}
        <path
          d="M 10 20 Q 90 5 170 35 T 230 25"
          stroke={colors.line}
          strokeWidth="1"
          strokeDasharray="3 5"
          opacity="0.6"
        />
        <path
          d="M 20 100 Q 110 80 180 110 T 235 95"
          stroke={colors.line}
          strokeWidth="1"
          strokeDasharray="3 5"
          opacity="0.6"
        />

        {/* Trail connector line (solid switchback trail from start to target) */}
        <path
          d="M 32 90 C 70 90, 80 40, 120 40 C 160 40, 170 85, 208 25"
          stroke={colors.accent}
          strokeWidth="2.5"
          strokeLinecap="round"
          strokeLinejoin="round"
        />

        {/* Intermediate waypoint dot */}
        <circle cx="120" cy="40" r="3.5" fill={colors.accent} />

        {/* Start waypoint circle */}
        <circle cx="32" cy="90" r="6" fill={colors.accent} />
        <circle cx="32" cy="90" r="2.5" fill={colors.ink === colors.accent ? '#FFFDF9' : colors.ink} />

        {/* Target beacon diamond */}
        <g transform="translate(208, 25)">
          <path
            d="M 0 -8 L 8 0 L 0 8 L -8 0 Z"
            fill={colors.highlight}
          />
          <circle cx="0" cy="0" r="1.5" fill="#FFFDF9" />
        </g>
      </svg>
    );
  }

  // variant === 'contours'
  return (
    <svg
      viewBox="0 0 380 280"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={`pointer-events-none select-none ${className}`}
      aria-hidden="true"
    >
      {/* Series of topographic contour rings */}
      <path
        d="M 60 280 C 80 210, 140 180, 220 190 C 290 200, 340 150, 380 140"
        stroke={colors.line}
        strokeWidth="1.5"
        strokeLinecap="round"
      />
      <path
        d="M 120 280 C 140 225, 180 205, 240 212 C 300 220, 340 185, 380 180"
        stroke={colors.line}
        strokeWidth="1.5"
        strokeLinecap="round"
      />
      <path
        d="M 180 280 C 200 240, 230 225, 275 230 C 320 235, 350 215, 380 215"
        stroke={colors.line}
        strokeWidth="1.5"
        strokeLinecap="round"
      />
      <path
        d="M 10 240 C 50 160, 120 130, 200 145 C 280 160, 330 100, 380 90"
        stroke={colors.line}
        strokeWidth="1.5"
        strokeLinecap="round"
      />
      <path
        d="M 0 170 C 60 100, 150 80, 230 95 C 310 110, 345 50, 380 40"
        stroke={colors.line}
        strokeWidth="1.5"
        strokeLinecap="round"
      />
      <path
        d="M 0 95 C 70 45, 170 30, 250 50 C 320 70, 355 15, 380 5"
        stroke={colors.line}
        strokeWidth="1.5"
        strokeLinecap="round"
      />
      {/* Accent elevation marker tick */}
      <circle cx="230" cy="95" r="2" fill={colors.line} opacity="0.8" />
      <circle cx="200" cy="145" r="2" fill={colors.line} opacity="0.8" />
    </svg>
  );
};

export default TrailPattern;

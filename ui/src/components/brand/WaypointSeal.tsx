import React from 'react';

export interface WaypointSealProps {
  state: 'done' | 'active' | 'upcoming';
  index?: number; // rendered in tabular numerals when state === "upcoming"
  size?: number; // default: 28
  pulse?: boolean; // triggers one-shot pass ring animation
  className?: string;
}

export const WaypointSeal: React.FC<WaypointSealProps> = ({
  state,
  index,
  size = 28,
  pulse = false,
  className = '',
}) => {
  const center = size / 2;
  const radius = (size - 4) / 2;

  return (
    <div
      className={`inline-flex items-center justify-center shrink-0 relative select-none ${className}`}
      style={{ width: size, height: size }}
      aria-label={`Waypoint state: ${state}${index !== undefined ? ` step ${index}` : ''}`}
    >
      <svg
        viewBox={`0 0 ${size} ${size}`}
        width={size}
        height={size}
        className="overflow-visible"
        aria-hidden="true"
      >
        {/* Pass pulse animation ring on newly completed node */}
        {state === 'done' && pulse && (
          <circle
            cx={center}
            cy={center}
            r={radius + 3}
            fill="none"
            stroke="#123A30"
            strokeWidth="2"
            className="anim-node-pulse"
            style={{ transformOrigin: `${center}px ${center}px` }}
          />
        )}

        {state === 'done' && (
          <>
            {/* Solid Forest Pine node */}
            <circle
              cx={center}
              cy={center}
              r={radius}
              fill="#123A30"
              stroke="#265D4E"
              strokeWidth="1"
            />
            {/* Warm Paper Checkmark */}
            <path
              d={`M ${center - radius * 0.45} ${center} L ${center - radius * 0.1} ${center + radius * 0.35} L ${center + radius * 0.48} ${center - radius * 0.35}`}
              fill="none"
              stroke="#F6F2E9"
              strokeWidth={Math.max(1.75, size * 0.08)}
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </>
        )}

        {state === 'active' && (
          <>
            {/* Outer dark rail ring */}
            <circle
              cx={center}
              cy={center}
              r={radius}
              fill="#B83812"
              stroke="#161A18"
              strokeWidth="2"
            />
            {/* Center beacon diamond */}
            <path
              d={`M ${center} ${center - radius * 0.4} L ${center + radius * 0.4} ${center} L ${center} ${center + radius * 0.4} L ${center - radius * 0.4} ${center} Z`}
              fill="#FFFDF9"
            />
          </>
        )}

        {state === 'upcoming' && (
          <>
            {/* Card stock background with dark border */}
            <circle
              cx={center}
              cy={center}
              r={radius}
              fill="#FFFDF9"
              stroke="#161A18"
              strokeWidth="1.5"
            />
            {index === undefined && (
              <circle
                cx={center}
                cy={center}
                r={radius * 0.3}
                fill="#161A18"
              />
            )}
          </>
        )}
      </svg>

      {/* Upcoming index numeral in IBM Plex Sans tabular-nums */}
      {state === 'upcoming' && index !== undefined && (
        <span
          className="num-ui absolute inset-0 flex items-center justify-center font-semibold text-[#161A18] leading-none pointer-events-none"
          style={{ fontSize: `${Math.round(size * 0.44)}px` }}
        >
          {index}
        </span>
      )}
    </div>
  );
};

export default WaypointSeal;

import React from 'react';

export interface LogoProps {
  size?: number; // default: 32 (px height/width of mark)
  withWordmark?: boolean; // default: false
  tone?: 'auto' | 'on-light' | 'on-dark'; // wordmark ink; default: "auto"
  className?: string;
}

export const Logo: React.FC<LogoProps> = ({
  size = 32,
  withWordmark = false,
  tone = 'auto',
  className = '',
}) => {
  const wordmarkSize = Math.round(size * 0.68);

  const wordmarkColorClass =
    tone === 'on-dark'
      ? 'text-[#F6F2E9]'
      : tone === 'on-light'
        ? 'text-[#161A18]'
        : 'text-ink';

  return (
    <div
      className={`sq-logo inline-flex items-center gap-[10px] select-none ${className}`}
      style={{ minHeight: size }}
    >
      <svg
        viewBox="0 0 32 32"
        width={size}
        height={size}
        className="shrink-0 overflow-visible"
        aria-hidden="true"
      >
        {/* Container tile with inset 1px stroke */}
        <rect
          x="0.5"
          y="0.5"
          width="31"
          height="31"
          rx="6.5"
          fill="#123A30"
          stroke="#265D4E"
          strokeWidth="1"
        />

        {/* Switchback S-Trail */}
        <path
          d="M 8.5 23 L 19 23 A 3.5 3.5 0 0 0 19 16 L 13 16 A 3.5 3.5 0 0 1 13 9 L 21.5 9"
          fill="none"
          stroke="#F6F2E9"
          strokeWidth="2.5"
          strokeLinecap="round"
          strokeLinejoin="round"
        />

        {/* Start waypoint */}
        <circle cx="8.5" cy="23" r="2.75" fill="#F6F2E9" />

        {/* Destination beacon (vermilion diamond) */}
        <path
          d="M 23.5 5.2 L 27.3 9 L 23.5 12.8 L 19.7 9 Z"
          fill="#FF7A45"
          className="sq-logo-beacon"
        />
      </svg>

      {withWordmark && (
        <span
          className={`font-display font-extrabold leading-none ${wordmarkColorClass}`}
          style={{
            fontSize: `${wordmarkSize}px`,
            letterSpacing: '-0.03em',
          }}
        >
          Sidequest
        </span>
      )}
    </div>
  );
};

export default Logo;

import { useState, useEffect } from 'react';
import { getTheme, setTheme, onThemeChange, type Theme } from '../lib/theme';

export interface ThemeSwitchProps {
  className?: string;
}

const OPTIONS: { value: Theme; label: string }[] = [
  { value: 'system', label: 'System' },
  { value: 'light', label: 'Light' },
  { value: 'dark', label: 'Dark' },
];

export function ThemeSwitch({ className = '' }: ThemeSwitchProps) {
  const [currentTheme, setCurrentTheme] = useState<Theme>(getTheme);

  useEffect(() => {
    return onThemeChange((newTheme) => {
      setCurrentTheme(newTheme);
    });
  }, []);

  const handleSelect = (theme: Theme) => {
    setTheme(theme);
    setCurrentTheme(theme);
  };

  return (
    <div
      role="radiogroup"
      aria-label="Theme preference"
      className={`inline-flex items-center gap-1 rounded-[var(--radius-md)] border border-border bg-surface-muted p-1 ${className}`}
    >
      {OPTIONS.map(({ value, label }) => {
        const isSelected = currentTheme === value;
        return (
          <button
            key={value}
            type="button"
            role="radio"
            aria-checked={isSelected}
            onClick={() => handleSelect(value)}
            className={`min-h-[32px] px-3.5 rounded-[var(--radius-sm)] text-[14px] cursor-pointer transition-opacity font-medium ${
              isSelected
                ? 'bg-surface text-ink font-semibold border border-border-strong'
                : 'text-ink-muted hover:text-ink border border-transparent'
            }`}
          >
            {label}
          </button>
        );
      })}
    </div>
  );
}

export default ThemeSwitch;

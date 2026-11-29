export type Theme = 'system' | 'light' | 'dark';

const STORAGE_KEY = 'sidequest-theme';
const EVENT_NAME = 'sidequest-theme-change';

export function getTheme(): Theme {
  try {
    const saved = localStorage.getItem(STORAGE_KEY);
    if (saved === 'light' || saved === 'dark') {
      return saved;
    }
  } catch {
    // LocalStorage might be restricted
  }
  return 'system';
}

export function setTheme(theme: Theme): void {
  try {
    if (theme === 'light' || theme === 'dark') {
      localStorage.setItem(STORAGE_KEY, theme);
    } else {
      localStorage.removeItem(STORAGE_KEY);
    }
  } catch {
    // LocalStorage might be restricted
  }

  try {
    if (theme === 'light' || theme === 'dark') {
      document.documentElement.setAttribute('data-theme', theme);
    } else {
      document.documentElement.removeAttribute('data-theme');
    }
    window.dispatchEvent(new CustomEvent<Theme>(EVENT_NAME, { detail: theme }));
  } catch {
    // Ignore DOM/window errors
  }
}

export function onThemeChange(callback: (theme: Theme) => void): () => void {
  const handler = (event: Event) => {
    const customEvent = event as CustomEvent<Theme>;
    callback(customEvent.detail ?? getTheme());
  };
  window.addEventListener(EVENT_NAME, handler);
  window.addEventListener('storage', handler);
  return () => {
    window.removeEventListener(EVENT_NAME, handler);
    window.removeEventListener('storage', handler);
  };
}

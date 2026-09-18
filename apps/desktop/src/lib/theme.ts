/** Light / dark theme (docs/DESIGN.md). The choice is a per-viewer convenience kept in localStorage; "system" follows
 *  the operating system. index.html applies it before React mounts, so the page never flashes the wrong theme. */
import { useEffect, useState } from 'react';

export type ThemeChoice = 'system' | 'light' | 'dark';
const KEY = 'are.theme';

function systemDark(): boolean {
  return typeof window !== 'undefined' && window.matchMedia?.('(prefers-color-scheme: dark)').matches;
}

export function readChoice(): ThemeChoice {
  try {
    const v = localStorage.getItem(KEY);
    return v === 'light' || v === 'dark' ? v : 'system';
  } catch {
    return 'system';
  }
}

/** The current choice, the theme it resolves to, and a setter that remembers it. */
export function useTheme(): { choice: ThemeChoice; resolved: 'light' | 'dark'; setChoice: (c: ThemeChoice) => void } {
  const [choice, setChoiceState] = useState<ThemeChoice>(readChoice);
  const [sysDark, setSysDark] = useState(systemDark);
  const resolved = choice === 'system' ? (sysDark ? 'dark' : 'light') : choice;
  useEffect(() => { document.documentElement.dataset.theme = resolved; }, [resolved]);
  useEffect(() => {
    const mq = window.matchMedia('(prefers-color-scheme: dark)');
    const onChange = () => setSysDark(mq.matches);
    mq.addEventListener('change', onChange);
    return () => mq.removeEventListener('change', onChange);
  }, []);
  const setChoice = (c: ThemeChoice) => {
    try { localStorage.setItem(KEY, c); } catch { /* storage unavailable: the choice lasts for this session */ }
    setChoiceState(c);
  };
  return { choice, resolved, setChoice };
}

/** The theme in effect, following changes made anywhere (for libraries that need a colour mode, e.g. React Flow). */
export function useResolvedTheme(): 'light' | 'dark' {
  const read = () => (document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light');
  const [theme, setTheme] = useState<'light' | 'dark'>(read);
  useEffect(() => {
    const obs = new MutationObserver(() => setTheme(read()));
    obs.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
    return () => obs.disconnect();
  }, []);
  return theme;
}

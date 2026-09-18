/**
 * A list whose new entries fade in once (4 px rise, 160 ms), so a change in a live list is noticed. Entries already
 * shown never animate again, and motion is off when the system asks for reduced motion (docs/DESIGN.md, Motion).
 *
 * Adapted from React Bits "AnimatedList" (https://reactbits.dev). Copyright (c) 2026 David Haz, MIT + Commons Clause
 * License Condition v1.0: used here as part of an application, as that licence permits.
 */
import { useState, type ReactNode } from 'react';
import { motion, useReducedMotion } from 'motion/react';

interface Seen { keys: string; seen: Set<string>; fresh: Set<string> }

export function AnimatedList<T>({ items, keyOf, render }: { items: T[]; keyOf: (item: T) => string; render: (item: T) => ReactNode }) {
  const reduce = useReducedMotion();
  const keys = items.map(keyOf);
  const signature = keys.join('\u0000');
  // Which keys are new since the last list: derived during render from the previous list (no effect, no ref)
  const [state, setState] = useState<Seen>(() => ({ keys: signature, seen: new Set(keys), fresh: new Set() }));
  if (state.keys !== signature) {
    setState({ keys: signature, seen: new Set([...state.seen, ...keys]), fresh: new Set(keys.filter(k => !state.seen.has(k))) });
  }
  return (
    <div role="list">
      {items.map((item, i) => {
        const fresh = state.fresh.has(keys[i]) && !reduce;
        return (
          <motion.div key={keys[i]} role="listitem" initial={fresh ? { opacity: 0, y: -4 } : false} animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.16, ease: [0.2, 0, 0, 1] }}>
            {render(item)}
          </motion.div>
        );
      })}
    </div>
  );
}

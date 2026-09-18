/** Glyphs for node families and packs (docs/DESIGN.md: lucide only, never emoji). Pack categories are matched by name. */
import { createElement } from 'react';
import {
  BarChart3, BookOpen, Box, Brain, Database, Dices, Merge, MessageSquareText, Network, Shuffle, Sigma, SquareFunction, Stethoscope, Type,
  type LucideIcon, type LucideProps,
} from 'lucide-react';

const BY_CATEGORY: Record<string, LucideIcon> = {
  'Input / output': Database, Transform: Shuffle, Combine: Merge, Statistics: Sigma, 'Machine learning': Network, Text: Type,
  Simulation: Dices, AI: MessageSquareText, 'Paper blocks': BookOpen, Visualise: BarChart3, Medical: Stethoscope, Psychology: Brain, 'My methods': SquareFunction,
};
const BY_PACK: Record<string, LucideIcon> = { medical: Stethoscope, psychology: Brain, core: Sigma, methods: SquareFunction };

export function categoryIcon(category: string | undefined): LucideIcon {
  return (category && BY_CATEGORY[category]) || Box;
}

const glyph = { size: 14, color: 'var(--text-3)', strokeWidth: 1.75, style: { flexShrink: 0 } };

/** The glyph of a node family. */
export function CategoryIcon({ category, ...props }: { category?: string } & LucideProps) {
  return createElement(categoryIcon(category), { ...glyph, ...props });
}

/** The glyph of a pack (pack.json still carries an emoji for older clients; the UI does not show it). */
export function PackIcon({ pack, ...props }: { pack: string } & LucideProps) {
  return createElement(BY_PACK[pack] ?? Box, { ...glyph, ...props });
}

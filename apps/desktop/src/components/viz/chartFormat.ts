/** Chart colours and number labels, shared by ChartView, Authoring and the Globe. */

export const PALETTES: Record<string, string[]> = {
  tableau10: ['#4e79a7', '#f28e2b', '#e15759', '#76b7b2', '#59a14f', '#edc948', '#b07aa1', '#ff9da7', '#9c755f', '#bab0ac'],
  // default: Okabe-Ito, distinguishable with colour-vision deficiencies (docs/DESIGN.md), then darker variants
  vivid: ['#0072B2', '#E69F00', '#009E73', '#D55E00', '#CC79A7', '#56B4E9', '#8C8C8C', '#004F7C', '#A16F00', '#006E50'],
  // viridis steps: perceptually uniform, for ordered categories
  ocean: ['#440154', '#482878', '#3E4A89', '#31688E', '#26828E', '#1F9E89', '#35B779', '#6DCD59', '#B4DE2C', '#FDE725'],
  warm: ['#D55E00', '#E69F00', '#CC79A7', '#A63603', '#F0A35E', '#8C510A', '#BF812D', '#DFC27D', '#B2182B', '#EF8A62'],
};

export function formatNumber(v: unknown): string {
  if (typeof v !== 'number') return v == null ? '∅' : String(v);
  const a = Math.abs(v);
  if (a >= 1e9) return `${(v / 1e9).toFixed(1)}B`;
  if (a >= 1e6) return `${(v / 1e6).toFixed(1)}M`;
  if (a >= 1e4) return `${(v / 1e3).toFixed(1)}K`;
  return Number.isInteger(v) ? v.toLocaleString() : v.toLocaleString(undefined, { maximumFractionDigits: 3 });
}

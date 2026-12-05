/**
 * Surge Suite — Canonical Brand Lightning Bolt Geometry
 *
 * Single source of truth for the official half-solid, half-dot-matrix
 * lightning bolt shared across the Welcome screen, UI logo component,
 * standalone SVG brand assets, and browser favicons.
 */

// Full-viewport Welcome screen atmospheric bolt geometry (420x720)
export const SURGE_BOLT_VIEWBOX = '0 0 420 720';
export const SURGE_BOLT_SQUARE_VIEWBOX = '-150 0 720 720';

export const SURGE_BOLT_POLYGON = [
  [268, 24],
  [82, 384],
  [198, 384],
  [152, 696],
  [338, 336],
  [222, 336],
];

export const SURGE_BOLT_PATH =
  'M 268 24 L 82 384 L 198 384 L 152 696 L 338 336 L 222 336 Z';

// Compact UI logo & favicon proportions (480x640, same 180-degree symmetric silhouette
// drafted with bolder proportions for crisp legibility at 16px-64px)
export const SURGE_COMPACT_VIEWBOX = '0 0 480 640';
export const SURGE_COMPACT_SQUARE_VIEWBOX = '-80 0 640 640';

export const SURGE_COMPACT_POLYGON = [
  [318, 24],
  [48, 344],
  [220, 344],
  [162, 616],
  [432, 296],
  [260, 296],
];

export const SURGE_COMPACT_PATH =
  'M 318 24 L 48 344 L 220 344 L 162 616 L 432 296 L 260 296 Z';

// Mask-free pure vector silhouette for 16px-32px favicons (maximum cross-browser crispness)
export const SURGE_FAVICON_UPPER_PATH =
  'M 318 24 L 48 344 L 391.5 344 L 432 296 L 260 296 Z';

export const SURGE_FAVICON_DOTS = [
  { cx: 244, cy: 392, r: 27 },
  { cx: 308, cy: 392, r: 27 },
  { cx: 364, cy: 392, r: 22 },
  { cx: 226, cy: 454, r: 27 },
  { cx: 290, cy: 454, r: 25 },
  { cx: 208, cy: 516, r: 26 },
  { cx: 264, cy: 516, r: 20 },
  { cx: 186, cy: 576, r: 25 },
];

export const SURGE_BOLT_PRESETS = {
  // Full-viewport Welcome screen atmospheric bolt (unchanged)
  hero: {
    width: 420,
    height: 720,
    viewBox: SURGE_BOLT_VIEWBOX,
    squareViewBox: SURGE_BOLT_SQUARE_VIEWBOX,
    polygon: SURGE_BOLT_POLYGON,
    path: SURGE_BOLT_PATH,
    minX: 82,
    maxX: 338,
    topY: 24,
    bottomY: 696,
    step: 8.5,
    originX: 155.5,
    originY: 685,
    startY: 276,
    blendEndY: 388,
    radiusStart: 2.55,
    radiusEnd: 2.15,
    radiusEndY: 418,
    minOpacity: 0.01,
    solidStops: [
      { offset: '0%', opacity: 0.52 },
      { offset: '41%', opacity: 0.52 },
      { offset: '50%', opacity: 0.3 },
      { offset: '58%', opacity: 0.08 },
      { offset: '64%', opacity: 0 },
    ],
  },
  // Medium-to-large UI brand mark (32px+)
  logo: {
    width: 480,
    height: 640,
    viewBox: SURGE_COMPACT_VIEWBOX,
    squareViewBox: SURGE_COMPACT_SQUARE_VIEWBOX,
    polygon: SURGE_COMPACT_POLYGON,
    path: SURGE_COMPACT_PATH,
    minX: 48,
    maxX: 432,
    topY: 24,
    bottomY: 616,
    step: 38,
    originX: 192,
    originY: 576,
    startY: 310,
    blendEndY: 374,
    radiusStart: 15.5,
    radiusEnd: 14.5,
    radiusEndY: 420,
    minOpacity: 0.06,
    solidStops: [
      { offset: '0%', opacity: 1 },
      { offset: '48%', opacity: 1 },
      { offset: '55%', opacity: 0.45 },
      { offset: '61%', opacity: 0 },
    ],
  },
  // Compact UI brand icon (18px - 31px, e.g. top-left sidebar logo)
  icon: {
    width: 480,
    height: 640,
    viewBox: SURGE_COMPACT_VIEWBOX,
    squareViewBox: SURGE_COMPACT_SQUARE_VIEWBOX,
    polygon: SURGE_COMPACT_POLYGON,
    path: SURGE_COMPACT_PATH,
    minX: 48,
    maxX: 432,
    topY: 24,
    bottomY: 616,
    step: 52,
    originX: 188,
    originY: 574,
    startY: 318,
    blendEndY: 366,
    radiusStart: 21.5,
    radiusEnd: 20.0,
    radiusEndY: 420,
    minOpacity: 0.1,
    solidStops: [
      { offset: '0%', opacity: 1 },
      { offset: '50%', opacity: 1 },
      { offset: '56%', opacity: 0.42 },
      { offset: '61%', opacity: 0 },
    ],
  },
};

function isPointInPolygon(px, py, polygon) {
  let inside = false;
  for (let i = 0, j = polygon.length - 1; i < polygon.length; j = i++) {
    const [xi, yi] = polygon[i];
    const [xj, yj] = polygon[j];
    const intersects =
      yi > py !== yj > py &&
      px < ((xj - xi) * (py - yi)) / (yj - yi) + xi;
    if (intersects) inside = !inside;
  }
  return inside;
}

function smoothstep(edge0, edge1, x) {
  const t = Math.max(0, Math.min(1, (x - edge0) / (edge1 - edge0)));
  return t * t * (3 - 2 * t);
}

const dotMatrixCache = new Map();

/**
 * Computes (and memoizes) the evenly distributed dot-matrix points inside the
 * lower half of the canonical Surge Suite lightning bolt for a given preset.
 */
export function buildSurgeBoltDotMatrix(presetName = 'hero') {
  if (dotMatrixCache.has(presetName)) {
    return dotMatrixCache.get(presetName);
  }

  const preset = SURGE_BOLT_PRESETS[presetName] || SURGE_BOLT_PRESETS.hero;
  const {
    polygon,
    minX,
    maxX,
    bottomY,
    step,
    originX,
    originY,
    startY,
    blendEndY,
    radiusStart,
    radiusEnd,
    radiusEndY,
    minOpacity = 0.01,
  } = preset;

  const dots = [];
  const firstCol = Math.ceil((minX - originX) / step);
  const lastCol = Math.floor((maxX - originX) / step);
  const firstRow = Math.ceil((startY - originY) / step);
  const lastRow = Math.floor((bottomY - originY) / step);

  for (let row = firstRow; row <= lastRow; row++) {
    const y = originY + row * step;
    const blend = smoothstep(startY, blendEndY, y);
    const radius = Number(
      (radiusStart - (radiusStart - radiusEnd) * smoothstep(startY, radiusEndY, y)).toFixed(2)
    );
    const opacity = Number(blend.toFixed(3));

    if (opacity <= minOpacity) continue;

    for (let col = firstCol; col <= lastCol; col++) {
      const x = originX + col * step;
      if (isPointInPolygon(x, y, polygon)) {
        dots.push({
          key: `${row}-${col}`,
          cx: Number(x.toFixed(2)),
          cy: Number(y.toFixed(2)),
          r: radius,
          opacity,
        });
      }
    }
  }

  dotMatrixCache.set(presetName, dots);
  return dots;
}

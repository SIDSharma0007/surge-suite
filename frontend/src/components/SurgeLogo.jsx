import React, { useId, useMemo } from 'react';
import {
  SURGE_BOLT_PRESETS,
  buildSurgeBoltDotMatrix,
} from '../assets/brand/surgeBoltGeometry';

/**
 * Official Surge Suite Brand Logo
 *
 * Monochromatic half-solid, half-dot-matrix lightning bolt derived from the
 * canonical Surge Suite lightning geometry. Adapts automatically to light and
 * dark themes via `var(--text-primary)` / `currentColor`.
 */
export default function SurgeLogo({
  size = 24,
  density,
  square = false,
  className,
  style,
  title = 'Surge Suite',
  decorative = true,
}) {
  const uid = useId().replace(/:/g, '');
  const numericSize = typeof size === 'number' ? size : parseFloat(size) || 24;
  const resolvedDensity = density || (numericSize < 34 ? 'icon' : 'logo');

  const preset = SURGE_BOLT_PRESETS[resolvedDensity] || SURGE_BOLT_PRESETS.icon;
  const dots = useMemo(
    () => buildSurgeBoltDotMatrix(resolvedDensity),
    [resolvedDensity]
  );

  const gradId = `surge-logo-solid-${uid}`;
  const maskId = `surge-logo-mask-${uid}`;

  const viewBox = square ? preset.squareViewBox : preset.viewBox;
  const aspectWidth =
    typeof size === 'number'
      ? Math.round((size * preset.width) / preset.height)
      : undefined;
  const width = square ? size : aspectWidth;
  const height = size;

  return (
    <svg
      width={width}
      height={height}
      viewBox={viewBox}
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={className}
      style={{
        display: 'inline-block',
        flexShrink: 0,
        color: 'var(--text-primary)',
        ...style,
      }}
      role={decorative ? undefined : 'img'}
      aria-hidden={decorative ? 'true' : undefined}
      aria-label={decorative ? undefined : title}
      focusable="false"
    >
      {!decorative && title ? <title>{title}</title> : null}
      <defs>
        <linearGradient
          id={gradId}
          x1="0"
          y1={preset.topY}
          x2="0"
          y2={preset.bottomY}
          gradientUnits="userSpaceOnUse"
        >
          {preset.solidStops.map((stop) => (
            <stop
              key={stop.offset}
              offset={stop.offset}
              stopColor="#ffffff"
              stopOpacity={stop.opacity}
            />
          ))}
        </linearGradient>

        <mask
          id={maskId}
          x="0"
          y="0"
          width={preset.width}
          height={preset.height}
          maskUnits="userSpaceOnUse"
        >
          <path d={preset.path} fill={`url(#${gradId})`} />
          <g fill="#ffffff">
            {dots.map((dot) => (
              <circle
                key={dot.key}
                cx={dot.cx}
                cy={dot.cy}
                r={dot.r}
                fillOpacity={dot.opacity}
              />
            ))}
          </g>
        </mask>
      </defs>

      <g mask={`url(#${maskId})`}>
        <rect
          x="0"
          y="0"
          width={preset.width}
          height={preset.height}
          fill="currentColor"
        />
      </g>
    </svg>
  );
}

import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import {
  SURGE_BOLT_PATH,
  SURGE_BOLT_VIEWBOX,
  SURGE_BOLT_PRESETS,
  buildSurgeBoltDotMatrix,
} from '../assets/brand/surgeBoltGeometry';
import '../components/SurgeTransitionOverlay.css';

const SurgeTransitionContext = createContext(null);

// Full cinematic transition stage timings (total ~1.28s)
const STAGE_ACTIVATING_MS = 120; // 100-150ms: press-in + bolt charge
const STAGE_DISCHARGING_MS = 220; // 150-250ms: powerful full-bolt & dot-matrix discharge
const STAGE_EXPANDING_MS = 360; // 250-400ms: illumination expands outward from bolt
const STAGE_PEAK_MS = 130; // 100-150ms: peak illumination & single route navigation
const STAGE_REVEALING_MS = 450; // 350-500ms: smooth reveal of facial recognition

// Abbreviated reduced-motion timings (total 260ms)
const REDUCED_ENTER_MS = 130;
const REDUCED_REVEAL_MS = 130;

function prefersReducedMotion() {
  if (typeof window === 'undefined' || !window.matchMedia) return false;
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches;
}

export function SurgeTransitionProvider({ children }) {
  const navigate = useNavigate();
  const location = useLocation();

  // Stages: 'idle' | 'activating' | 'discharging' | 'expanding' | 'peak' | 'revealing'
  //         | 'reduced-enter' | 'reduced-reveal'
  const [stage, setStage] = useState('idle');
  const [transitionId, setTransitionId] = useState(0);

  const timersRef = useRef([]);
  const isRunningRef = useRef(false);
  const expectedTargetRef = useRef(null);
  const boltDots = useMemo(() => buildSurgeBoltDotMatrix('hero'), []);
  const heroSolidStops = SURGE_BOLT_PRESETS.hero.solidStops;

  const clearAllTimers = useCallback(() => {
    timersRef.current.forEach((id) => window.clearTimeout(id));
    timersRef.current = [];
  }, []);

  const resetTransition = useCallback(() => {
    clearAllTimers();
    isRunningRef.current = false;
    expectedTargetRef.current = null;
    setStage('idle');
  }, [clearAllTimers]);

  // Cleanup all timers if provider unmounts
  useEffect(() => {
    return () => {
      clearAllTimers();
      isRunningRef.current = false;
    };
  }, [clearAllTimers]);

  // If the user navigates unexpectedly away via browser controls during transition, clean up safely
  useEffect(() => {
    if (!isRunningRef.current) return;
    const target = expectedTargetRef.current;
    if (location.pathname !== '/' && location.pathname !== target) {
      resetTransition();
    }
  }, [location.pathname, resetTransition]);

  const startEntryTransition = useCallback(
    (targetPath = '/authenticate', { onDischarge } = {}) => {
      if (isRunningRef.current) return false;

      isRunningRef.current = true;
      expectedTargetRef.current = targetPath;
      clearAllTimers();
      setTransitionId((prev) => prev + 1);

      const schedule = (fn, delayMs) => {
        const id = window.setTimeout(fn, delayMs);
        timersRef.current.push(id);
      };

      if (prefersReducedMotion()) {
        setStage('reduced-enter');
        schedule(() => {
          navigate(targetPath);
          setStage('reduced-reveal');
        }, REDUCED_ENTER_MS);
        schedule(() => {
          resetTransition();
        }, REDUCED_ENTER_MS + REDUCED_REVEAL_MS);
        return true;
      }

      // Phase 1: Button activation & bolt charge (0 -> 120ms)
      setStage('activating');

      // Phase 2: Dedicated powerful electrical discharge (120 -> 340ms)
      const tDischarge = STAGE_ACTIVATING_MS;
      schedule(() => {
        setStage('discharging');
        if (typeof onDischarge === 'function') {
          onDischarge();
        }
      }, tDischarge);

      // Phase 3: Expanding monochromatic illumination originating from the bolt (340 -> 700ms)
      const tExpand = tDischarge + STAGE_DISCHARGING_MS;
      schedule(() => {
        setStage('expanding');
      }, tExpand);

      // Phase 4: Peak illumination (700 -> 830ms) + single route navigation at midpoint
      const tPeak = tExpand + STAGE_EXPANDING_MS;
      schedule(() => {
        setStage('peak');
      }, tPeak);

      schedule(() => {
        navigate(targetPath);
      }, tPeak + Math.round(STAGE_PEAK_MS * 0.45));

      // Phase 5: Controlled reveal of facial recognition underneath (830 -> 1280ms)
      const tReveal = tPeak + STAGE_PEAK_MS;
      schedule(() => {
        setStage('revealing');
      }, tReveal);

      // Complete: remove all transition overlays cleanly
      schedule(() => {
        resetTransition();
      }, tReveal + STAGE_REVEALING_MS);

      return true;
    },
    [clearAllTimers, navigate, resetTransition]
  );

  const contextValue = useMemo(
    () => ({
      stage,
      isTransitioning: stage !== 'idle',
      startEntryTransition,
    }),
    [stage, startEntryTransition]
  );

  const showOverlay =
    stage === 'expanding' ||
    stage === 'peak' ||
    stage === 'revealing' ||
    stage === 'reduced-enter' ||
    stage === 'reduced-reveal';

  return (
    <SurgeTransitionContext.Provider value={contextValue}>
      {children}

      {showOverlay && (
        <div
          key={transitionId}
          className={`surge-tx-overlay surge-tx-stage-${stage}`}
          aria-hidden="true"
        >
          {/* Expanding radial monochromatic illumination originating from the centered lightning bolt */}
          <div className="surge-tx-bloom" />

          {/* Luminous bolt core flaring at peak brightness as the origin of the discharge */}
          {(stage === 'expanding' || stage === 'peak') && (
            <div className="surge-tx-bolt-wrap">
              <svg
                className="surge-tx-bolt-halo"
                viewBox={SURGE_BOLT_VIEWBOX}
                fill="none"
                xmlns="http://www.w3.org/2000/svg"
                focusable="false"
              >
                <path d={SURGE_BOLT_PATH} fill="currentColor" />
              </svg>

              <svg
                className="surge-tx-bolt-core"
                viewBox={SURGE_BOLT_VIEWBOX}
                fill="none"
                xmlns="http://www.w3.org/2000/svg"
                focusable="false"
              >
                <defs>
                  <linearGradient
                    id="surge-tx-solid-grad"
                    x1="0"
                    y1="24"
                    x2="0"
                    y2="696"
                    gradientUnits="userSpaceOnUse"
                  >
                    {heroSolidStops.map((stop) => (
                      <stop
                        key={stop.offset}
                        offset={stop.offset}
                        stopColor="#ffffff"
                        stopOpacity={Math.min(1, stop.opacity * 1.45)}
                      />
                    ))}
                  </linearGradient>
                  <mask
                    id="surge-tx-bolt-mask"
                    x="0"
                    y="0"
                    width="420"
                    height="720"
                    maskUnits="userSpaceOnUse"
                  >
                    <path d={SURGE_BOLT_PATH} fill="url(#surge-tx-solid-grad)" />
                    <g fill="#ffffff">
                      {boltDots.map((dot) => (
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
                <g mask="url(#surge-tx-bolt-mask)">
                  <rect width="420" height="720" fill="currentColor" />
                </g>
              </svg>
            </div>
          )}

          {/* Full-viewport luminous monochromatic veil for peak handoff & smooth reveal */}
          <div className="surge-tx-veil" />
        </div>
      )}
    </SurgeTransitionContext.Provider>
  );
}

export function useSurgeTransition() {
  const ctx = useContext(SurgeTransitionContext);
  if (!ctx) {
    throw new Error('useSurgeTransition must be used within a SurgeTransitionProvider');
  }
  return ctx;
}

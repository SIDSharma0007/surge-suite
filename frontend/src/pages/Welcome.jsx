import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Volume2, VolumeX } from 'lucide-react';
import ThemeToggle from '../components/ThemeToggle';
import { useSurgeTransition } from '../context/SurgeTransitionContext';
import { createThunderAudio } from '../utils/thunderAudio';
import {
  SURGE_BOLT_PATH,
  SURGE_BOLT_PRESETS,
  SURGE_BOLT_VIEWBOX,
  buildSurgeBoltDotMatrix,
} from '../assets/brand/surgeBoltGeometry';
import './Welcome.css';

// Entrance choreography timings (ms)
const INITIAL_HOLD_MS = 90;
const REVEAL_DURATION_MS = 1350;

// Ambient double-flash scheduling parameters
const FLASH_INTERVAL_SECONDS = [2, 3, 4, 5];
const DOUBLE_FLASH_DURATION_MIN_MS = 530;
const DOUBLE_FLASH_DURATION_MAX_MS = 610;
const AFTERGLOW_DURATION_MIN_MS = 270;
const AFTERGLOW_DURATION_MAX_MS = 390;

function randomInRange(min, max) {
  return min + Math.random() * (max - min);
}

function pickRandomIntervalMs() {
  const index = Math.floor(Math.random() * FLASH_INTERVAL_SECONDS.length);
  return FLASH_INTERVAL_SECONDS[index] * 1000;
}

function getPrefersReducedMotion() {
  if (typeof window === 'undefined' || !window.matchMedia) return false;
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches;
}

export default function Welcome() {
  const { stage: transitionStage, isTransitioning, startEntryTransition } =
    useSurgeTransition();

  const enterBtnRef = useRef(null);
  const flashCounterRef = useRef(0);
  const thunderRef = useRef(null);
  const soundEnabledRef = useRef(false);

  // Entrance sequence: 'initial' -> 'reveal' (1.35s) -> 'ready' (content + immediate double-flash)
  const [phase, setPhase] = useState(() =>
    getPrefersReducedMotion() ? 'ready' : 'initial'
  );
  const [reducedMotion, setReducedMotion] = useState(getPrefersReducedMotion);
  const [activeFlash, setActiveFlash] = useState(null);
  const [soundEnabled, setSoundEnabled] = useState(false);

  const boltDots = useMemo(() => buildSurgeBoltDotMatrix('hero'), []);
  const heroSolidStops = SURGE_BOLT_PRESETS.hero.solidStops;

  // Keep ref in sync so audio triggers inside timers always see latest user choice
  useEffect(() => {
    soundEnabledRef.current = soundEnabled;
  }, [soundEnabled]);

  // Dispose Web Audio resources cleanly on unmount
  useEffect(() => {
    return () => {
      if (thunderRef.current) {
        thunderRef.current.dispose();
        thunderRef.current = null;
      }
    };
  }, []);

  const handleToggleSound = useCallback(async () => {
    if (soundEnabledRef.current) {
      setSoundEnabled(false);
      if (thunderRef.current) {
        thunderRef.current.stopAll();
      }
      return;
    }

    if (!thunderRef.current) {
      thunderRef.current = createThunderAudio();
    }
    const unlocked = await thunderRef.current.unlock();
    if (unlocked) {
      setSoundEnabled(true);
    }
  }, []);

  const handleEnter = useCallback(() => {
    if (isTransitioning) return;

    // Immediately pause any in-flight ambient flash
    setActiveFlash(null);

    startEntryTransition('/authenticate', {
      onDischarge: () => {
        if (soundEnabledRef.current && thunderRef.current) {
          thunderRef.current.playRumble({
            intensity: 1.15,
            isEntryDischarge: true,
          });
        }
      },
    });
  }, [isTransitioning, startEntryTransition]);

  // Track prefers-reduced-motion changes dynamically
  useEffect(() => {
    if (typeof window === 'undefined' || !window.matchMedia) return undefined;
    const mediaQuery = window.matchMedia('(prefers-reduced-motion: reduce)');
    const handleChange = (event) => {
      setReducedMotion(event.matches);
      if (event.matches) {
        setActiveFlash(null);
        setPhase('ready');
      }
    };

    mediaQuery.addEventListener('change', handleChange);
    return () => {
      mediaQuery.removeEventListener('change', handleChange);
    };
  }, []);

  // Reveal sequence: initial -> 1.35s top-to-bottom reveal -> ready (runs once on mount)
  useEffect(() => {
    if (getPrefersReducedMotion()) {
      setPhase('ready');
      return undefined;
    }

    const revealTimer = window.setTimeout(() => {
      setPhase('reveal');
    }, INITIAL_HOLD_MS);

    const readyTimer = window.setTimeout(() => {
      setPhase('ready');
    }, INITIAL_HOLD_MS + REVEAL_DURATION_MS);

    return () => {
      window.clearTimeout(revealTimer);
      window.clearTimeout(readyTimer);
    };
  }, []);

  // Immediate initial double-flash upon reveal completion, then recursive random {2, 3, 4, 5}s intervals.
  // Pauses cleanly as soon as the cinematic entry transition begins.
  useEffect(() => {
    if (phase !== 'ready' || reducedMotion || isTransitioning) {
      setActiveFlash(null);
      return undefined;
    }

    let cancelled = false;
    let mainTimerId = null;
    let soundTimerId = null;

    const triggerDoubleFlash = () => {
      if (cancelled) return;

      const flashDuration = Math.round(
        randomInRange(DOUBLE_FLASH_DURATION_MIN_MS, DOUBLE_FLASH_DURATION_MAX_MS)
      );
      const afterglowDuration = Math.round(
        randomInRange(AFTERGLOW_DURATION_MIN_MS, AFTERGLOW_DURATION_MAX_MS)
      );
      const totalDuration = flashDuration + afterglowDuration;
      const intensity = Number(randomInRange(0.88, 1.14).toFixed(2));
      const afterglowIntensity = Number(randomInRange(0.82, 1.18).toFixed(2));
      flashCounterRef.current += 1;

      setActiveFlash({
        id: flashCounterRef.current,
        flashDuration,
        afterglowDuration,
        totalDuration,
        intensity,
        afterglowIntensity,
      });

      // Trigger subtle thunder only after the stronger second flash (~36% into flashDuration)
      if (soundEnabledRef.current && thunderRef.current) {
        const secondFlashDelay = Math.round(flashDuration * 0.36);
        soundTimerId = window.setTimeout(() => {
          if (!cancelled && soundEnabledRef.current && thunderRef.current) {
            thunderRef.current.playRumble({ intensity });
          }
        }, secondFlashDelay);
      }

      mainTimerId = window.setTimeout(() => {
        if (cancelled) return;
        setActiveFlash(null);

        const nextWaitMs = pickRandomIntervalMs();
        mainTimerId = window.setTimeout(triggerDoubleFlash, nextWaitMs);
      }, totalDuration + 30);
    };

    // Fire the initial double-flash immediately after the lightning bolt finishes revealing
    triggerDoubleFlash();

    return () => {
      cancelled = true;
      if (mainTimerId !== null) window.clearTimeout(mainTimerId);
      if (soundTimerId !== null) window.clearTimeout(soundTimerId);
      setActiveFlash(null);
    };
  }, [phase, reducedMotion, isTransitioning]);

  // Enter key triggers the exact same cinematic transition as clicking "Enter the Surge"
  useEffect(() => {
    const handleKeyDown = (event) => {
      if (
        isTransitioning ||
        event.key !== 'Enter' ||
        event.repeat ||
        event.isComposing ||
        event.metaKey ||
        event.ctrlKey ||
        event.altKey ||
        event.shiftKey
      ) {
        return;
      }

      // Preserve standard keyboard activation on other interactive elements (e.g. ThemeToggle, Sound toggle)
      const target = event.target;
      if (
        target instanceof HTMLElement &&
        target !== enterBtnRef.current &&
        target.closest('button, a, input, select, textarea, [role="button"]')
      ) {
        return;
      }

      event.preventDefault();
      handleEnter();
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => {
      window.removeEventListener('keydown', handleKeyDown);
    };
  }, [handleEnter, isTransitioning]);

  const isBoltRevealed = phase !== 'initial';
  const isContentVisible = phase === 'ready';

  const pageClassName = [
    'welcome-page',
    isBoltRevealed ? 'is-bolt-revealed' : '',
    isContentVisible ? 'is-content-visible' : '',
    isTransitioning ? 'is-transitioning' : '',
    transitionStage !== 'idle' ? `is-tx-${transitionStage}` : '',
  ]
    .filter(Boolean)
    .join(' ');

  return (
    <div className={pageClassName} data-phase={phase}>
      {/* 1. Atmospheric Ambient Illumination Behind the Lightning Bolt */}
      <div className="welcome-ambient-layer" aria-hidden="true">
        <div className="welcome-ambient-glow" />
        {activeFlash && (
          <div
            key={`amb-${activeFlash.id}`}
            className="welcome-ambient-pulse"
            style={{
              '--flash-intensity': activeFlash.intensity,
              '--flash-total-duration': `${activeFlash.totalDuration}ms`,
            }}
          />
        )}
      </div>

      {/* Stationary Full-Viewport Lightning Background with Top-to-Bottom Strike Reveal */}
      <div className="welcome-bg" aria-hidden="true">
        {/* Light-mode-only subtle cool-white bolt glow synced to Flash 2 */}
        {activeFlash && (
          <svg
            key={`glow-${activeFlash.id}`}
            className="welcome-bolt-glow"
            viewBox={SURGE_BOLT_VIEWBOX}
            fill="none"
            xmlns="http://www.w3.org/2000/svg"
            focusable="false"
            style={{
              '--flash-intensity': activeFlash.intensity,
              '--flash-duration': `${activeFlash.flashDuration}ms`,
            }}
          >
            <path d={SURGE_BOLT_PATH} fill="currentColor" />
          </svg>
        )}

        {/* Phase 2 Cinematic Entry Discharge Aura */}
        {transitionStage === 'discharging' && (
          <svg
            className="welcome-discharge-halo"
            viewBox={SURGE_BOLT_VIEWBOX}
            fill="none"
            xmlns="http://www.w3.org/2000/svg"
            focusable="false"
          >
            <path d={SURGE_BOLT_PATH} fill="currentColor" />
          </svg>
        )}

        <svg
          className="welcome-bolt-svg"
          viewBox={SURGE_BOLT_VIEWBOX}
          fill="none"
          xmlns="http://www.w3.org/2000/svg"
          focusable="false"
        >
          <defs>
            {/* Vertical fade for upper solid half dissolving into dot matrix */}
            <linearGradient
              id="welcome-bolt-solid-grad"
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
                  stopOpacity={stop.opacity}
                />
              ))}
            </linearGradient>

            {/* Composite mask: solid upper bolt seamlessly transitioning into lower dot matrix */}
            <mask
              id="welcome-bolt-composite-mask"
              x="0"
              y="0"
              width="420"
              height="720"
              maskUnits="userSpaceOnUse"
            >
              <path d={SURGE_BOLT_PATH} fill="url(#welcome-bolt-solid-grad)" />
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

            {/* Dedicated lower dot-matrix mask for progressive Phase 2 entry discharge */}
            <mask
              id="welcome-bolt-dots-only-mask"
              x="0"
              y="0"
              width="420"
              height="720"
              maskUnits="userSpaceOnUse"
            >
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

          {/* Base resting bolt silhouette */}
          <g
            mask="url(#welcome-bolt-composite-mask)"
            className="welcome-bolt-base"
          >
            <rect
              x="0"
              y="0"
              width="420"
              height="720"
              fill="currentColor"
            />
          </g>

          {/* 4. Subtle Residual Lightning Afterglow across solid & dot-matrix halves */}
          {activeFlash && (
            <g
              key={`afterglow-${activeFlash.id}`}
              mask="url(#welcome-bolt-composite-mask)"
              className="welcome-bolt-afterglow"
              style={{
                '--afterglow-intensity': activeFlash.afterglowIntensity,
                '--flash-total-duration': `${activeFlash.totalDuration}ms`,
              }}
            >
              <rect
                x="0"
                y="0"
                width="420"
                height="720"
                fill="currentColor"
              />
            </g>
          )}

          {/* Phase 2 Cinematic Entry Discharge: intense upper solid + progressive lower dot-matrix surge */}
          {transitionStage === 'discharging' && (
            <>
              <g
                mask="url(#welcome-bolt-composite-mask)"
                className="welcome-discharge-solid"
              >
                <rect
                  x="0"
                  y="0"
                  width="420"
                  height="720"
                  fill="currentColor"
                />
              </g>
              <g
                mask="url(#welcome-bolt-dots-only-mask)"
                className="welcome-discharge-dots"
              >
                <rect
                  x="0"
                  y="0"
                  width="420"
                  height="720"
                  fill="currentColor"
                />
              </g>
            </>
          )}
        </svg>
      </div>

      {/* 2. Subtle Static Film Grain Texture */}
      <div className="welcome-film-grain" aria-hidden="true" />

      {/* Ambient Double-Flash Lightning Illumination Overlay */}
      {activeFlash && (
        <div
          key={activeFlash.id}
          className="welcome-flash-overlay welcome-flash-double"
          style={{
            '--flash-intensity': activeFlash.intensity,
            '--flash-duration': `${activeFlash.flashDuration}ms`,
          }}
          aria-hidden="true"
        />
      )}

      {/* Phase 2 Stronger Entry Discharge Screen-Wide Illumination */}
      {transitionStage === 'discharging' && (
        <div className="welcome-discharge-flash" aria-hidden="true" />
      )}

      {/* Discreet Top-Right Controls: Optional Thunder Sound Toggle + Theme Toggle */}
      <div className="welcome-controls">
        <button
          type="button"
          className={`welcome-sound-btn ${soundEnabled ? 'is-active' : ''}`}
          onClick={handleToggleSound}
          aria-label={soundEnabled ? 'Mute thunder sound' : 'Enable thunder sound'}
          aria-pressed={soundEnabled}
          title={soundEnabled ? 'Mute ambient thunder' : 'Enable ambient thunder'}
          disabled={isTransitioning}
        >
          {soundEnabled ? (
            <Volume2 size={16} strokeWidth={1.9} />
          ) : (
            <VolumeX size={16} strokeWidth={1.9} />
          )}
        </button>
        <ThemeToggle />
      </div>

      <div className="welcome-spacer-top" aria-hidden="true" />

      {/* Minimal Foreground Identity */}
      <main className="welcome-hero">
        <p className="welcome-brand-id">SURGE SUITE / PERSONAL COMPUTING</p>
        <h1 className="welcome-title">Welcome to Surge Suite.</h1>
        <p className="welcome-subtitle">
          Your workspace. Your intelligence. Your flow.
        </p>
      </main>

      <div className="welcome-spacer-bottom" aria-hidden="true" />

      {/* Primary Entry Action */}
      <div className="welcome-action-dock">
        <button
          ref={enterBtnRef}
          type="button"
          className={`welcome-enter-btn ${
            transitionStage === 'activating' ? 'is-activating' : ''
          }`}
          onClick={handleEnter}
          disabled={isTransitioning}
          aria-keyshortcuts="Enter"
        >
          Enter the Surge
        </button>
      </div>
    </div>
  );
}

import React, { useEffect, useMemo, useRef, useState } from 'react';

declare global {
  interface Window {
    Plyr?: any;
  }
}

interface PlyrVideoPlayerProps {
  src: string;
  /**
   * Default playback speed to use when no stored preference exists.
   * Note: Plyr exposes speed via settings menu.
   */
  defaultPlaybackSpeed: number;
  speedOptions?: number[];
  className?: string;
  onLoadError?: (message: string) => void;
}

const DEFAULT_SPEED_OPTIONS = [0.5, 1, 1.5, 2];
const PLAYBACK_SPEED_STORAGE_KEY = 'replay.video.playbackRate';

// CDN assets (no npm install required)
const PLYR_CSS_URL = 'https://cdn.jsdelivr.net/npm/plyr@3.7.8/dist/plyr.css';
const PLYR_JS_URL = 'https://cdn.jsdelivr.net/npm/plyr@3.7.8/dist/plyr.polyfilled.min.js';

function loadCssOnce(href: string) {
  const existing = document.querySelector<HTMLLinkElement>(`link[rel="stylesheet"][href="${href}"]`);
  if (existing) return;
  const link = document.createElement('link');
  link.rel = 'stylesheet';
  link.href = href;
  document.head.appendChild(link);
}

function loadScriptOnce(src: string): Promise<void> {
  const existing = document.querySelector<HTMLScriptElement>(`script[src="${src}"]`);
  if (existing) {
    // If it already loaded, resolve immediately.
    if ((existing as any).dataset?.loaded === 'true') return Promise.resolve();
    return new Promise((resolve, reject) => {
      existing.addEventListener('load', () => resolve(), { once: true });
      existing.addEventListener('error', () => reject(new Error('Failed to load script')), { once: true });
    });
  }

  return new Promise((resolve, reject) => {
    const script = document.createElement('script');
    script.src = src;
    script.async = true;
    script.addEventListener(
      'load',
      () => {
        (script as any).dataset.loaded = 'true';
        resolve();
      },
      { once: true }
    );
    script.addEventListener('error', () => reject(new Error('Failed to load script')), { once: true });
    document.body.appendChild(script);
  });
}

function getStoredPlaybackRate(): number | null {
  try {
    const stored = window.localStorage.getItem(PLAYBACK_SPEED_STORAGE_KEY);
    const parsed = stored ? Number(stored) : undefined;
    if (parsed && Number.isFinite(parsed) && parsed > 0) return parsed;
    return null;
  } catch {
    return null;
  }
}

function setStoredPlaybackRate(rate: number) {
  try {
    window.localStorage.setItem(PLAYBACK_SPEED_STORAGE_KEY, String(rate));
  } catch {
    // ignore
  }
}

export function PlyrVideoPlayer({
  src,
  defaultPlaybackSpeed,
  speedOptions = DEFAULT_SPEED_OPTIONS,
  className,
  onLoadError
}: PlyrVideoPlayerProps) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const plyrRef = useRef<any>(null);
  const [isEnhanced, setIsEnhanced] = useState(false);

  const initialSpeed = useMemo(() => getStoredPlaybackRate() ?? defaultPlaybackSpeed, [defaultPlaybackSpeed]);

  useEffect(() => {
    const video = videoRef.current;
    if (!video) return;

    // Always keep native src current (works for both enhanced and fallback modes).
    video.src = src;
  }, [src]);

  useEffect(() => {
    let cancelled = false;

    const enhance = async () => {
      try {
        loadCssOnce(PLYR_CSS_URL);
        await loadScriptOnce(PLYR_JS_URL);
        if (cancelled) return;

        const PlyrCtor = window.Plyr;
        const video = videoRef.current;
        if (!PlyrCtor || !video) throw new Error('Plyr not available');

        // Cleanup any previous instance.
        if (plyrRef.current) {
          try {
            plyrRef.current.destroy();
          } catch {
            // ignore
          }
          plyrRef.current = null;
        }

        const player = new PlyrCtor(video, {
          controls: [
            'play-large',
            'play',
            'progress',
            'current-time',
            'mute',
            'volume',
            'settings',
            'fullscreen'
          ],
          settings: ['speed'],
          speed: {
            selected: initialSpeed,
            options: speedOptions
          }
        });

        player.on('ratechange', () => {
          const rate = Number(player.speed);
          if (Number.isFinite(rate) && rate > 0) setStoredPlaybackRate(rate);
        });

        // Ensure the selected speed actually applies even if source load resets state.
        player.speed = initialSpeed;

        plyrRef.current = player;
        setIsEnhanced(true);
      } catch (e) {
        const msg = e instanceof Error ? e.message : 'Failed to load enhanced player';
        onLoadError?.(msg);
        setIsEnhanced(false);
      }
    };

    enhance();

    return () => {
      cancelled = true;
      if (plyrRef.current) {
        try {
          plyrRef.current.destroy();
        } catch {
          // ignore
        }
        plyrRef.current = null;
      }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialSpeed, speedOptions.join('|')]);

  return (
    <video
      ref={videoRef}
      // When Plyr enhances, it will hide native controls and render its own.
      // If enhancement fails, native controls remain available.
      controls={!isEnhanced}
      className={className}
    >
      Your browser does not support video playback.
    </video>
  );
}


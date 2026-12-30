"use client";

import * as React from "react";

interface ScrollCanvasBackgroundProps {
  frames: string[];
}

export function ScrollCanvasBackground({ frames }: ScrollCanvasBackgroundProps) {
  const canvasRef = React.useRef<HTMLCanvasElement | null>(null);
  const imagesRef = React.useRef<(HTMLImageElement | null)[]>([]);
  const targetFrameRef = React.useRef(0);
  const currentFrameRef = React.useRef(-1);
  const rafRef = React.useRef<number | null>(null);

  const drawFrame = React.useCallback((index: number) => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const img = imagesRef.current[index];
    if (!img || !img.complete || img.naturalWidth === 0) return;

    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const width = window.innerWidth;
    const height = window.innerHeight;

    if (canvas.width !== Math.floor(width * dpr) || canvas.height !== Math.floor(height * dpr)) {
      canvas.width = Math.floor(width * dpr);
      canvas.height = Math.floor(height * dpr);
    }

    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, width, height);

    // Cover-fit scaling so the frame fills the viewport cleanly without distortion.
    const scale = Math.max(width / img.naturalWidth, height / img.naturalHeight);
    const drawW = img.naturalWidth * scale;
    const drawH = img.naturalHeight * scale;
    const dx = (width - drawW) / 2;
    const dy = (height - drawH) / 2;

    ctx.drawImage(img, dx, dy, drawW, drawH);
    currentFrameRef.current = index;
  }, []);

  // Gracefully preload frames in small batches so UI rendering stays responsive.
  React.useEffect(() => {
    if (frames.length === 0) return;
    let cancelled = false;
    imagesRef.current = new Array(frames.length).fill(null);

    const loadFrame = (idx: number) => {
      if (cancelled || idx >= frames.length) return;
      const img = new Image();
      img.decoding = "async";
      img.src = frames[idx];
      img.onload = () => {
        if (cancelled) return;
        imagesRef.current[idx] = img;
        if (idx === 0 && currentFrameRef.current === -1) {
          drawFrame(0);
        } else if (idx === targetFrameRef.current) {
          drawFrame(idx);
        }
      };
    };

    // Load frame 0 immediately for instant first paint, then batch-load the rest.
    loadFrame(0);
    let cursor = 1;
    const batchSize = 8;

    const loadNextBatch = () => {
      if (cancelled || cursor >= frames.length) return;
      const end = Math.min(cursor + batchSize, frames.length);
      for (let i = cursor; i < end; i++) {
        loadFrame(i);
      }
      cursor = end;
      if (cursor < frames.length) {
        window.setTimeout(loadNextBatch, 60);
      }
    };

    const timer = window.setTimeout(loadNextBatch, 100);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [frames, drawFrame]);

  // Map window.scrollY smoothly to frame index using requestAnimationFrame.
  React.useEffect(() => {
    if (frames.length === 0) return;

    const scheduleRender = () => {
      if (rafRef.current !== null) return;
      rafRef.current = window.requestAnimationFrame(() => {
        rafRef.current = null;
        const maxScroll = Math.max(
          document.documentElement.scrollHeight - window.innerHeight,
          1
        );
        const progress = Math.min(Math.max(window.scrollY / maxScroll, 0), 1);
        const nextIdx = Math.min(
          frames.length - 1,
          Math.floor(progress * (frames.length - 1))
        );
        targetFrameRef.current = nextIdx;

        // Find requested frame or nearest loaded fallback frame.
        if (imagesRef.current[nextIdx]?.complete) {
          if (currentFrameRef.current !== nextIdx) {
            drawFrame(nextIdx);
          }
        } else {
          for (let offset = 1; offset < frames.length; offset++) {
            const before = nextIdx - offset;
            if (before >= 0 && imagesRef.current[before]?.complete) {
              if (currentFrameRef.current !== before) drawFrame(before);
              break;
            }
          }
        }
      });
    };

    window.addEventListener("scroll", scheduleRender, { passive: true });
    window.addEventListener("resize", scheduleRender, { passive: true });
    scheduleRender();

    return () => {
      window.removeEventListener("scroll", scheduleRender);
      window.removeEventListener("resize", scheduleRender);
      if (rafRef.current !== null) {
        window.cancelAnimationFrame(rafRef.current);
      }
    };
  }, [frames.length, drawFrame]);

  if (frames.length === 0) return null;

  return (
    <div className="pointer-events-none fixed inset-0 z-0 overflow-hidden" aria-hidden="true">
      <canvas
        ref={canvasRef}
        className="h-full w-full opacity-55 transition-opacity duration-500"
      />
      <div className="absolute inset-0 bg-gradient-to-b from-white/25 via-transparent to-white/35" />
    </div>
  );
}

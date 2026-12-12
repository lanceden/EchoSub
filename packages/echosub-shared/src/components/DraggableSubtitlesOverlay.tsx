"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import type {
  SubtitleDisplayMode,
  SubtitleFontScale,
} from "../lib/subtitles";

interface Props {
  zh?: string;
  en?: string;
  displayMode: SubtitleDisplayMode;
  fontScale: SubtitleFontScale;
  bgOpacity: number;
  containerRef: React.RefObject<HTMLDivElement | null>;
}

interface Position {
  x: number;
  y: number;
}

const FONT_SIZE_CLASSES: Record<
  SubtitleFontScale,
  { zh: string; en: string }
> = {
  sm: { zh: "text-sm sm:text-base", en: "text-xs" },
  md: { zh: "text-base sm:text-lg", en: "text-xs sm:text-sm" },
  lg: { zh: "text-lg sm:text-2xl", en: "text-sm sm:text-base" },
};

export default function DraggableSubtitlesOverlay({
  zh,
  en,
  displayMode,
  fontScale,
  bgOpacity,
  containerRef,
}: Props) {
  const overlayRef = useRef<HTMLDivElement>(null);
  const [position, setPosition] = useState<Position | null>(null);
  const [isDragging, setIsDragging] = useState(false);
  const dragOffsetRef = useRef<Position>({ x: 0, y: 0 });
  const hasCustomPosRef = useRef(false);

  const clampPosition = useCallback(
    (x: number, y: number): Position => {
      const container = containerRef.current;
      const overlay = overlayRef.current;
      if (!container || !overlay) return { x, y };

      const maxX = Math.max(0, container.clientWidth - overlay.offsetWidth);
      const maxY = Math.max(0, container.clientHeight - overlay.offsetHeight);

      return {
        x: Math.min(Math.max(0, x), maxX),
        y: Math.min(Math.max(0, y), maxY),
      };
    },
    [containerRef],
  );

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    const observer = new ResizeObserver(() => {
      if (hasCustomPosRef.current) {
        setPosition((prev) =>
          prev ? clampPosition(prev.x, prev.y) : prev,
        );
      }
    });

    observer.observe(container);
    return () => observer.disconnect();
  }, [clampPosition, containerRef]);

  const onPointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    const container = containerRef.current;
    const overlay = overlayRef.current;
    if (!container || !overlay) return;

    e.preventDefault();
    e.currentTarget.setPointerCapture(e.pointerId);

    const containerRect = container.getBoundingClientRect();
    const overlayRect = overlay.getBoundingClientRect();
    const currentPos = position ?? {
      x: overlayRect.left - containerRect.left,
      y: overlayRect.top - containerRect.top,
    };

    dragOffsetRef.current = {
      x: e.clientX - containerRect.left - currentPos.x,
      y: e.clientY - containerRect.top - currentPos.y,
    };
    setPosition(currentPos);
    setIsDragging(true);
    hasCustomPosRef.current = true;
  };

  const onPointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!isDragging || !containerRef.current) return;
    const containerRect = containerRef.current.getBoundingClientRect();
    const nextX = e.clientX - containerRect.left - dragOffsetRef.current.x;
    const nextY = e.clientY - containerRect.top - dragOffsetRef.current.y;
    setPosition(clampPosition(nextX, nextY));
  };

  const onPointerUp = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!isDragging) return;
    if (e.currentTarget.hasPointerCapture(e.pointerId)) {
      e.currentTarget.releasePointerCapture(e.pointerId);
    }
    setIsDragging(false);
  };

  const showZh = (displayMode === "bilingual" || displayMode === "zh") && zh;
  const showEn = (displayMode === "bilingual" || displayMode === "en") && en;
  if (!showZh && !showEn) return null;

  const fontClasses = FONT_SIZE_CLASSES[fontScale];

  return (
    <div
      ref={overlayRef}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={onPointerUp}
      style={{
        ...(position
          ? { left: position.x, top: position.y }
          : { left: "50%", bottom: 52, transform: "translateX(-50%)" }),
        backgroundColor: `rgba(9, 10, 15, ${bgOpacity})`,
      }}
      className={`absolute z-40 max-w-[90%] select-none rounded-xl border border-white/10 px-5 py-2.5 text-center text-white shadow-2xl backdrop-blur-md space-y-1 touch-none ${
        isDragging ? "cursor-grabbing ring-1 ring-teal-400/60" : "cursor-grab"
      }`}
    >
      {showZh && (
        <div className={`${fontClasses.zh} font-semibold tracking-wide leading-snug drop-shadow`}>
          {zh}
        </div>
      )}
      {showEn && (
        <div className={`${fontClasses.en} text-zinc-300 leading-snug`}>
          {en}
        </div>
      )}
    </div>
  );
}

"use client";

import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import ReactPlayer from "react-player";
import { Minimize2 } from "lucide-react";
import {
  formatDisplayTime,
  type SubtitleCue,
  type SubtitleDisplayMode,
  type SubtitleFontScale,
} from "@/lib/subtitles";
import DraggableSubtitlesOverlay from "./DraggableSubtitlesOverlay";

const emptySubscribe = () => () => {};

export interface AbLoopRange {
  startMs: number;
  endMs: number | null;
}

interface SeekRequest {
  seconds: number;
  seq: number;
}

interface Props {
  videoUrl: string;
  isLocalMedia?: boolean;
  activeCue: SubtitleCue | null;
  displayMode: SubtitleDisplayMode;
  fontScale: SubtitleFontScale;
  bgOpacity: number;
  resetSignal: number;
  seekRequest: SeekRequest | null;
  playbackRate?: number;
  abLoop?: AbLoopRange | null;
  togglePlaySignal?: number;
  fullscreenSignal?: number;
  onTimeUpdateMs: (ms: number) => void;
}

export default function EchoSubPlayer({
  videoUrl,
  isLocalMedia = false,
  activeCue,
  displayMode,
  fontScale,
  bgOpacity,
  resetSignal,
  seekRequest,
  playbackRate = 1,
  abLoop = null,
  togglePlaySignal = 0,
  fullscreenSignal = 0,
  onTimeUpdateMs,
}: Props) {
  const [isFullscreen, setIsFullscreen] = useState(false);
  const mounted = useSyncExternalStore(
    emptySubscribe,
    () => true,
    () => false,
  );
  const containerRef = useRef<HTMLDivElement>(null);
  const mediaRef = useRef<HTMLVideoElement | null>(null);

  useEffect(() => {
    const handleFullscreenChange = () => {
      // 若瀏覽器原生 <video> 自己進入全螢幕，會蓋掉外層字幕框；自動改切為容器全螢幕
      if (
        document.fullscreenElement &&
        document.fullscreenElement === mediaRef.current &&
        containerRef.current
      ) {
        void document
          .exitFullscreen?.()
          .then(() => containerRef.current?.requestFullscreen?.())
          .catch(() => {});
        return;
      }
      setIsFullscreen(Boolean(document.fullscreenElement));
    };
    document.addEventListener("fullscreenchange", handleFullscreenChange);
    return () => {
      document.removeEventListener("fullscreenchange", handleFullscreenChange);
    };
  }, []);

  useEffect(() => {
    if (!seekRequest || !mediaRef.current) return;
    mediaRef.current.currentTime = seekRequest.seconds;
  }, [seekRequest]);

  useEffect(() => {
    const el = mediaRef.current;
    if (!el) return;
    try {
      el.playbackRate = playbackRate;
    } catch {
      // ignore unsupported media elements
    }
  }, [playbackRate, videoUrl]);

  const lastToggleSignalRef = useRef(togglePlaySignal);
  useEffect(() => {
    if (togglePlaySignal === lastToggleSignalRef.current) return;
    lastToggleSignalRef.current = togglePlaySignal;
    const el = mediaRef.current;
    if (!el) return;
    if (el.paused) {
      void el.play?.().catch(() => {});
    } else {
      el.pause?.();
    }
  }, [togglePlaySignal]);

  const lastFullscreenSignalRef = useRef(fullscreenSignal);
  useEffect(() => {
    if (fullscreenSignal === lastFullscreenSignalRef.current) return;
    lastFullscreenSignalRef.current = fullscreenSignal;
    if (document.fullscreenElement) {
      void document.exitFullscreen?.();
    } else {
      void containerRef.current?.requestFullscreen?.();
    }
  }, [fullscreenSignal]);

  const toggleFullscreen = () => {
    if (document.fullscreenElement) {
      document.exitFullscreen?.();
    } else {
      containerRef.current?.requestFullscreen?.();
    }
  };

  const handleTimeUpdate = (e: React.SyntheticEvent<HTMLVideoElement>) => {
    const ms = e.currentTarget.currentTime * 1000;
    if (abLoop && abLoop.endMs !== null && ms >= abLoop.endMs) {
      e.currentTarget.currentTime = abLoop.startMs / 1000;
      onTimeUpdateMs(abLoop.startMs);
      return;
    }
    onTimeUpdateMs(ms);
  };

  return (
    <div
      ref={containerRef}
      className={`group relative aspect-video w-full overflow-hidden bg-black shadow-2xl shadow-black/60 ${
        isFullscreen
          ? "h-full max-h-none rounded-none border-0"
          : "max-h-[calc(100vh-260px)] min-h-[240px] rounded-2xl border border-white/10"
      }`}
    >
      {mounted &&
        (isLocalMedia ? (
          <video
            key={videoUrl}
            ref={mediaRef}
            src={videoUrl}
            controls
            controlsList="nofullscreen"
            onDoubleClick={toggleFullscreen}
            className="h-full w-full bg-black object-contain"
            onTimeUpdate={handleTimeUpdate}
          />
        ) : (
          <ReactPlayer
            key={videoUrl}
            ref={mediaRef}
            src={videoUrl}
            controls
            playbackRate={playbackRate}
            width="100%"
            height="100%"
            onTimeUpdate={handleTimeUpdate}
          />
        ))}

      {(playbackRate !== 1 || abLoop) && (
        <div className="pointer-events-none absolute top-3 left-3 z-30 flex flex-wrap items-center gap-1.5">
          {playbackRate !== 1 && (
            <div className="rounded-lg border border-white/15 bg-zinc-950/80 px-2 py-1 font-mono text-[11px] font-medium text-amber-300 backdrop-blur-md">
              {playbackRate}x
            </div>
          )}
          {abLoop && (
            <div className="rounded-lg border border-teal-400/40 bg-teal-950/80 px-2.5 py-1 font-mono text-[11px] font-medium text-teal-200 backdrop-blur-md">
              {abLoop.endMs !== null
                ? `A-B 循環 ${formatDisplayTime(abLoop.startMs)} → ${formatDisplayTime(abLoop.endMs)}`
                : `A 點已設 ${formatDisplayTime(abLoop.startMs)}（按 B 設終點）`}
            </div>
          )}
        </div>
      )}

      {activeCue && (
        <DraggableSubtitlesOverlay
          key={resetSignal}
          zh={activeCue.zh}
          en={activeCue.en}
          displayMode={displayMode}
          fontScale={fontScale}
          bgOpacity={bgOpacity}
          containerRef={containerRef}
        />
      )}

      {isFullscreen && (
        <button
          type="button"
          title="退出全螢幕 (Esc / F)"
          onClick={toggleFullscreen}
          className="absolute top-3 right-3 z-30 flex items-center gap-1.5 rounded-lg border border-white/15 bg-zinc-950/75 px-2.5 py-1.5 text-xs font-medium text-zinc-100 opacity-0 backdrop-blur-md transition group-hover:opacity-100 hover:border-teal-400/50 hover:bg-zinc-900"
        >
          <Minimize2 className="h-3.5 w-3.5" />
          退出全螢幕
        </button>
      )}
    </div>
  );
}

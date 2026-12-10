"use client";

import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import ReactPlayer from "react-player";
import { Maximize2, Minimize2 } from "lucide-react";
import type {
  SubtitleCue,
  SubtitleDisplayMode,
  SubtitleFontScale,
} from "@/lib/subtitles";
import DraggableSubtitlesOverlay from "./DraggableSubtitlesOverlay";

const emptySubscribe = () => () => {};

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

  const toggleFullscreen = () => {
    if (document.fullscreenElement) {
      document.exitFullscreen?.();
    } else {
      containerRef.current?.requestFullscreen?.();
    }
  };

  const handleTimeUpdate = (e: React.SyntheticEvent<HTMLVideoElement>) => {
    onTimeUpdateMs(e.currentTarget.currentTime * 1000);
  };

  return (
    <div
      ref={containerRef}
      className="group relative aspect-video w-full overflow-hidden rounded-2xl border border-white/10 bg-black shadow-2xl shadow-black/60"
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
            width="100%"
            height="100%"
            onTimeUpdate={handleTimeUpdate}
          />
        ))}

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

      <button
        type="button"
        title={isFullscreen ? "退出全螢幕" : "劇院全螢幕（保留自訂雙語字幕）"}
        onClick={toggleFullscreen}
        className="absolute top-3 right-3 z-30 flex items-center gap-1.5 rounded-lg border border-white/15 bg-zinc-950/75 px-2.5 py-1.5 text-xs font-medium text-zinc-100 opacity-85 backdrop-blur-md transition hover:border-teal-400/50 hover:bg-zinc-900 hover:opacity-100"
      >
        {isFullscreen ? (
          <>
            <Minimize2 className="h-3.5 w-3.5" />
            退出全螢幕
          </>
        ) : (
          <>
            <Maximize2 className="h-3.5 w-3.5" />
            全螢幕
          </>
        )}
      </button>
    </div>
  );
}

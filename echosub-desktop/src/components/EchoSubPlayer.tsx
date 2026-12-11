import {
  memo,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type RefObject,
} from "react";
import ReactPlayer from "react-player";
import { Minimize2 } from "lucide-react";
import {
  formatDisplayTime,
  type SubtitleCue,
  type SubtitleDisplayMode,
  type SubtitleFontScale,
} from "@/lib/subtitles";
import DraggableSubtitlesOverlay from "./DraggableSubtitlesOverlay";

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

function appendQueryParams(
  rawUrl: string,
  params: Record<string, string>,
): string {
  try {
    const parsed = new URL(rawUrl);
    for (const [key, value] of Object.entries(params)) {
      parsed.searchParams.set(key, value);
    }
    return parsed.toString();
  } catch {
    const sep = rawUrl.includes("?") ? "&" : "?";
    const qs = Object.entries(params)
      .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(v)}`)
      .join("&");
    return `${rawUrl}${sep}${qs}`;
  }
}

interface MemoizedReactPlayerProps {
  videoUrl: string;
  playbackRate: number;
  volume: number;
  muted: boolean;
  mediaRef: RefObject<HTMLVideoElement | null>;
  onTimeUpdate: (e: React.SyntheticEvent<HTMLVideoElement>) => void;
  onVolumeChange: (e: React.SyntheticEvent<HTMLVideoElement>) => void;
}

const MemoizedReactPlayer = memo(function MemoizedReactPlayer({
  videoUrl,
  playbackRate,
  volume,
  muted,
  mediaRef,
  onTimeUpdate,
  onVolumeChange,
}: MemoizedReactPlayerProps) {
  return (
    <ReactPlayer
      key={videoUrl}
      ref={mediaRef}
      src={videoUrl}
      controls
      playbackRate={playbackRate}
      volume={volume}
      muted={muted}
      width="100%"
      height="100%"
      onTimeUpdate={onTimeUpdate}
      onVolumeChange={onVolumeChange}
    />
  );
});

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
  const [volume, setVolume] = useState(1);
  const [muted, setMuted] = useState(false);
  const [transcodeState, setTranscodeState] = useState<{
    sourceUrl: string;
    offsetSec: number;
  } | null>(null);

  const containerRef = useRef<HTMLDivElement>(null);
  const mediaRef = useRef<HTMLVideoElement | null>(null);
  const volumeSyncTimerRef = useRef<number | null>(null);

  const useTranscode =
    isLocalMedia && transcodeState?.sourceUrl === videoUrl;
  const transcodeOffsetSec = useTranscode ? transcodeState.offsetSec : 0;

  const timeUpdateLatestRef = useRef({
    abLoop,
    onTimeUpdateMs,
    useTranscode,
    transcodeOffsetSec,
    videoUrl,
  });

  useEffect(() => {
    timeUpdateLatestRef.current = {
      abLoop,
      onTimeUpdateMs,
      useTranscode,
      transcodeOffsetSec,
      videoUrl,
    };
  }, [abLoop, onTimeUpdateMs, useTranscode, transcodeOffsetSec, videoUrl]);

  useEffect(() => {
    return () => {
      if (volumeSyncTimerRef.current !== null) {
        window.clearTimeout(volumeSyncTimerRef.current);
      }
    };
  }, []);

  const effectiveVideoUrl = useMemo(() => {
    if (!useTranscode) return videoUrl;
    const params: Record<string, string> = { transcode: "1" };
    if (transcodeOffsetSec > 0) {
      params.t = transcodeOffsetSec.toFixed(2);
    }
    return appendQueryParams(videoUrl, params);
  }, [useTranscode, videoUrl, transcodeOffsetSec]);

  useEffect(() => {
    const handleFullscreenChange = () => {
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
    if (!seekRequest) return;
    if (useTranscode) {
      setTranscodeState({
        sourceUrl: videoUrl,
        offsetSec: Math.max(0, seekRequest.seconds),
      });
      return;
    }
    if (!mediaRef.current) return;
    mediaRef.current.currentTime = seekRequest.seconds;
  }, [seekRequest, useTranscode, videoUrl]);

  useEffect(() => {
    const el = mediaRef.current;
    if (!el) return;
    try {
      el.playbackRate = playbackRate;
    } catch {
      // ignore unsupported media elements
    }
  }, [playbackRate, effectiveVideoUrl]);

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
      void document.exitFullscreen?.();
    } else {
      void containerRef.current?.requestFullscreen?.();
    }
  };

  const handleTimeUpdate = useCallback(
    (e: React.SyntheticEvent<HTMLVideoElement>) => {
      const {
        abLoop: currentAbLoop,
        onTimeUpdateMs: notifyTimeMs,
        useTranscode: currentUseTranscode,
        transcodeOffsetSec: currentOffsetSec,
        videoUrl: currentVideoUrl,
      } = timeUpdateLatestRef.current;
      const sec = e.currentTarget.currentTime + currentOffsetSec;
      const ms = sec * 1000;
      if (
        currentAbLoop &&
        currentAbLoop.endMs !== null &&
        ms >= currentAbLoop.endMs
      ) {
        if (currentUseTranscode) {
          setTranscodeState({
            sourceUrl: currentVideoUrl,
            offsetSec: Math.max(0, currentAbLoop.startMs / 1000),
          });
        } else {
          e.currentTarget.currentTime = currentAbLoop.startMs / 1000;
        }
        notifyTimeMs(currentAbLoop.startMs);
        return;
      }
      notifyTimeMs(ms);
    },
    [],
  );

  const handleVolumeChange = useCallback(
    (e: React.SyntheticEvent<HTMLVideoElement>) => {
      const target = (e.currentTarget ?? mediaRef.current) as
        | HTMLVideoElement
        | null;
      const capturedVolume = target?.volume;
      const capturedMuted = target?.muted;

      if (volumeSyncTimerRef.current !== null) {
        window.clearTimeout(volumeSyncTimerRef.current);
      }
      volumeSyncTimerRef.current = window.setTimeout(() => {
        volumeSyncTimerRef.current = null;
        const el = mediaRef.current;
        const nextVolume =
          typeof el?.volume === "number" && Number.isFinite(el.volume)
            ? el.volume
            : capturedVolume;
        const nextMuted =
          typeof el?.muted === "boolean" ? el.muted : capturedMuted;

        if (
          typeof nextVolume === "number" &&
          Number.isFinite(nextVolume) &&
          nextVolume >= 0 &&
          nextVolume <= 1
        ) {
          setVolume(nextVolume);
        }
        if (typeof nextMuted === "boolean") {
          setMuted(nextMuted);
        }
      }, 150);
    },
    [],
  );

  const handleLocalVideoError = () => {
    if (!isLocalMedia || useTranscode || !videoUrl.startsWith("http")) return;
    setTranscodeState({ sourceUrl: videoUrl, offsetSec: 0 });
  };

  const handleLoadedMetadata = (e: React.SyntheticEvent<HTMLVideoElement>) => {
    if (!isLocalMedia || useTranscode || !videoUrl.startsWith("http")) return;
    const isAudioOnly = /\.(mp3|wav|m4a|flac|ogg|aac)(?:$|[?#])/i.test(videoUrl);
    if (!isAudioOnly && e.currentTarget.videoWidth === 0) {
      setTranscodeState({ sourceUrl: videoUrl, offsetSec: 0 });
    }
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
      {isLocalMedia ? (
        <video
          key={effectiveVideoUrl}
          ref={mediaRef}
          src={effectiveVideoUrl}
          controls
          autoPlay={useTranscode}
          controlsList="nofullscreen"
          onDoubleClick={toggleFullscreen}
          onError={handleLocalVideoError}
          onLoadedMetadata={handleLoadedMetadata}
          className="h-full w-full bg-black object-contain"
          onTimeUpdate={handleTimeUpdate}
        />
      ) : (
        <MemoizedReactPlayer
          videoUrl={videoUrl}
          playbackRate={playbackRate}
          volume={volume}
          muted={muted}
          mediaRef={mediaRef}
          onTimeUpdate={handleTimeUpdate}
          onVolumeChange={handleVolumeChange}
        />
      )}

      {(useTranscode || playbackRate !== 1 || abLoop) && (
        <div className="pointer-events-none absolute top-3 left-3 z-30 flex flex-wrap items-center gap-1.5">
          {useTranscode && (
            <div className="rounded-lg border border-teal-400/30 bg-zinc-950/80 px-2.5 py-1 text-[11px] text-teal-200 backdrop-blur-md">
              FFmpeg 相容串流播放中（點擊右側字幕可跳轉時間軸）
            </div>
          )}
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

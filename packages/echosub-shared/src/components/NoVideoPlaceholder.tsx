"use client";

import { FolderOpen, RotateCcw, Subtitles } from "lucide-react";

/** 卸下影片前的播放器狀態，供「沿用剛才的影片」還原。 */
export interface VideoSnapshot {
  activeUrl: string;
  isLocalMedia: boolean;
  selectedMediaName: string | null;
  videoTitle: string | null;
  selectedMediaPath?: string | null;
}

interface Props {
  onPickVideo: () => void;
  /** 沒有可還原的影片時不傳 */
  onRestoreVideo?: () => void;
}

/** 只載入字幕、尚未配對影片時取代播放器的空白區塊。 */
export default function NoVideoPlaceholder({
  onPickVideo,
  onRestoreVideo,
}: Props) {
  return (
    <div className="flex aspect-video max-h-[calc(100vh-260px)] min-h-[240px] w-full flex-col items-center justify-center space-y-4 rounded-xl border border-dashed border-white/15 bg-[#161822]/85 p-8 text-center">
      <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-teal-500/15 ring-1 ring-teal-400/30">
        <Subtitles className="h-6 w-6 text-teal-400" />
      </div>
      <div className="space-y-1">
        <p className="text-sm font-semibold text-[#e4e6f0]">
          目前只載入字幕，尚未配對影片
        </p>
        <p className="text-xs text-[#82879e]">
          翻譯、編輯與儲存不受影響。線上影片可到「線上影片網址」貼上後載入。
        </p>
      </div>
      <div className="flex flex-wrap items-center justify-center gap-2">
        <button
          type="button"
          onClick={onPickVideo}
          className="inline-flex items-center gap-1.5 rounded-lg bg-teal-500 px-3.5 py-1.5 text-xs font-semibold text-zinc-950 transition hover:bg-teal-400"
        >
          <FolderOpen className="h-3.5 w-3.5" />
          選擇對應影片
        </button>
        {onRestoreVideo && (
          <button
            type="button"
            onClick={onRestoreVideo}
            className="inline-flex items-center gap-1.5 rounded-lg border border-white/[0.1] bg-white/[0.04] px-3 py-1.5 text-xs font-medium text-[#c8cce0] transition hover:bg-white/[0.08]"
          >
            <RotateCcw className="h-3.5 w-3.5" />
            沿用剛才的影片
          </button>
        )}
      </div>
    </div>
  );
}

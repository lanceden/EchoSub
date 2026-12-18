export interface SiblingSrtInfo {
  filePath: string;
  fileName: string;
  content: string;
}

export interface OpenMediaResult {
  filePath: string;
  fileName: string;
  siblingSrt: SiblingSrtInfo | null;
}

export interface OpenSrtResult {
  filePath: string;
  fileName: string;
  content: string;
}

export interface SaveSrtResult {
  saved: boolean;
  filePath?: string;
}

export interface BackendInfoResult {
  apiUrl: string;
  healthy: boolean;
  managedByApp: boolean;
  apiDir: string | null;
  recentLogs: string[];
}

export interface SaveFileFilter {
  name: string;
  extensions: string[];
}

export interface SaveFileDialogOptions {
  title?: string;
  defaultPath?: string;
  content: string;
  filters?: SaveFileFilter[];
}

export interface UpdatePrefs {
  /** 啟動時是否自動檢查新版 */
  enabled: boolean;
  /** 使用者按「略過此版」的版本號 */
  skippedVersion: string | null;
  currentVersion: string;
}

export interface UpdateCheckResult {
  status: "available" | "latest" | "error";
  currentVersion: string;
  latestVersion?: string;
  /** GitHub Release 頁面（只提示，不自動下載） */
  url?: string;
}

export interface AgentSkillTargetStatus {
  id: "antigravity" | "claude" | "codex";
  label: string;
  targetPath: string;
  installed: boolean;
  installedVersion: string | null;
  outdated: boolean;
}

export interface AgentSkillsStatusResult {
  available: boolean;
  bundledVersion: string;
  targets: AgentSkillTargetStatus[];
}

export interface AgentSkillSyncResult {
  ok: boolean;
  targetId: string;
  version?: string;
  targetPath?: string;
  error?: string;
}

export interface EchoSubDesktopAPI {
  isDesktop: boolean;
  platform: string;
  apiUrl: string;
  openMediaDialog: () => Promise<OpenMediaResult | null>;
  openMediaMultipleDialog: () => Promise<string[]>;
  openSrtDialog: () => Promise<OpenSrtResult | null>;
  saveSrtDialog: (
    defaultPath: string,
    content: string,
  ) => Promise<SaveSrtResult>;
  saveFileDialog: (options: SaveFileDialogOptions) => Promise<SaveSrtResult>;
  readSiblingSrt: (mediaFilePath: string) => Promise<SiblingSrtInfo | null>;
  getBackendInfo: () => Promise<BackendInfoResult>;
  restartBackend: () => Promise<{
    started: boolean;
    reused: boolean;
    apiDir: string | null;
    apiUrl: string;
  }>;
  openLogFolder: () => Promise<void>;
  openExternal: (url: string) => Promise<void>;
  getUpdatePrefs: () => Promise<UpdatePrefs>;
  setUpdateCheckEnabled: (enabled: boolean) => Promise<void>;
  skipUpdateVersion: (version: string) => Promise<void>;
  checkForUpdate: () => Promise<UpdateCheckResult>;
  getAgentSkillsStatus: () => Promise<AgentSkillsStatusResult>;
  syncAgentSkill: (
    targetId: AgentSkillTargetStatus["id"],
  ) => Promise<AgentSkillSyncResult>;
  getPathForFile: (file: File) => string;
  onOpenMediaFile: (callback: (payload: OpenMediaResult) => void) => () => void;
}

declare global {
  interface Window {
    echosubDesktop?: EchoSubDesktopAPI;
  }
}

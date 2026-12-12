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
  getPathForFile: (file: File) => string;
  onOpenMediaFile: (callback: (payload: OpenMediaResult) => void) => () => void;
}

declare global {
  interface Window {
    echosubDesktop?: EchoSubDesktopAPI;
  }
}

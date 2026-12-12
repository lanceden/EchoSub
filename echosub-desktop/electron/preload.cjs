const { contextBridge, ipcRenderer, webUtils } = require("electron");

contextBridge.exposeInMainWorld("echosubDesktop", {
  isDesktop: true,
  platform: process.platform,
  apiUrl: `http://127.0.0.1:${process.env.ECHOSUB_API_PORT || 8000}`,
  openMediaDialog: () => ipcRenderer.invoke("dialog:openMedia"),
  openMediaMultipleDialog: () =>
    ipcRenderer.invoke("dialog:openMediaMultiple"),
  openSrtDialog: () => ipcRenderer.invoke("dialog:openSrt"),
  saveSrtDialog: (defaultPath, content) =>
    ipcRenderer.invoke("dialog:saveSrt", { defaultPath, content }),
  saveFileDialog: (options) => ipcRenderer.invoke("dialog:saveFile", options),
  readSiblingSrt: (mediaFilePath) =>
    ipcRenderer.invoke("fs:readSiblingSrt", mediaFilePath),
  getBackendInfo: () => ipcRenderer.invoke("backend:getInfo"),
  restartBackend: () => ipcRenderer.invoke("backend:restart"),
  openLogFolder: () => ipcRenderer.invoke("shell:openLogFolder"),
  openExternal: (url) => ipcRenderer.invoke("shell:openExternal", url),
  getPathForFile: (file) => {
    try {
      return webUtils.getPathForFile(file);
    } catch {
      return "";
    }
  },
  onOpenMediaFile: (callback) => {
    const listener = (_event, payload) => callback(payload);
    ipcRenderer.on("echosub:open-media-file", listener);
    return () => ipcRenderer.removeListener("echosub:open-media-file", listener);
  },
});

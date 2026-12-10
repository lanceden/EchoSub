import { spawn } from "node:child_process";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

const rootDir = resolve(fileURLToPath(new URL("..", import.meta.url)));
const isWindows = process.platform === "win32";
const services = [
  {
    name: "frontend",
    command: process.execPath,
    args: ["node_modules/next/dist/bin/next", "dev"],
    cwd: resolve(rootDir, "echosub-ui"),
  },
  {
    name: "backend",
    command: process.env.PYTHON ?? (isWindows ? "python" : "python3"),
    args: ["-m", "uvicorn", "main:app", "--reload", "--port", "8000"],
    cwd: resolve(rootDir, "echosub-api"),
  },
];
const requestedService = process.argv[2];
const selectedServices = requestedService
  ? services.filter((service) => service.name === requestedService)
  : services;

if (selectedServices.length === 0) {
  console.error(`Unknown service "${requestedService}". Use frontend or backend.`);
  process.exit(1);
}

const children = [];
let stopping = false;

function stop(code) {
  if (stopping) return;
  stopping = true;
  process.exitCode = code;

  for (const child of children) {
    if (child.exitCode === null && !child.killed) child.kill();
  }
}

for (const service of selectedServices) {
  const child = spawn(service.command, service.args, {
    cwd: service.cwd,
    stdio: "inherit",
  });
  children.push(child);
  child.on("error", (error) => {
    console.error(`Failed to start ${service.name}: ${error.message}`);
    stop(1);
  });
  child.on("exit", (code, signal) => {
    if (!stopping) {
      console.error(
        `${service.name} stopped${signal ? ` (${signal})` : ` with exit code ${code}`}.`,
      );
      stop(code ?? 1);
    }
  });
}

process.on("SIGINT", () => stop(0));
process.on("SIGTERM", () => stop(0));

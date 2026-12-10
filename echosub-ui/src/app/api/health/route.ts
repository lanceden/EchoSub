import { NextResponse } from "next/server";

const RAW_API_BASE_URL =
  process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";

// Windows 上 Node.js 的 localhost 常優先解析為 IPv6 ::1，而 uvicorn 預設綁定 IPv4 127.0.0.1
const SERVER_API_BASE_URL = RAW_API_BASE_URL.replace(
  "://localhost",
  "://127.0.0.1",
);

export async function GET() {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 3000);

  try {
    const res = await fetch(`${SERVER_API_BASE_URL}/health`, {
      signal: controller.signal,
      cache: "no-store",
    });
    if (!res.ok) {
      return NextResponse.json({ online: false });
    }
    const data = await res.json();
    return NextResponse.json({ online: true, ...data });
  } catch {
    return NextResponse.json({ online: false });
  } finally {
    clearTimeout(timer);
  }
}

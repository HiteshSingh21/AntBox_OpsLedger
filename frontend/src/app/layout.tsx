import fs from "node:fs";
import path from "node:path";
import type { Metadata } from "next";
import { Instrument_Serif, JetBrains_Mono, Plus_Jakarta_Sans } from "next/font/google";
import type { ReactNode } from "react";
import { CursorGlow } from "@/components/CursorGlow";
import { ScrollCanvasBackground } from "@/components/ScrollCanvasBackground";
import "./globals.css";

const instrumentSerif = Instrument_Serif({
  subsets: ["latin"],
  weight: "400",
  style: ["normal", "italic"],
  variable: "--font-serif",
  display: "swap",
});

const plusJakarta = Plus_Jakarta_Sans({
  subsets: ["latin"],
  variable: "--font-sans",
  display: "swap",
});

const jetbrainsMono = JetBrains_Mono({
  subsets: ["latin"],
  variable: "--font-mono",
  display: "swap",
});

export const metadata: Metadata = {
  title: "OpsLedger — Operations Console",
  description: "Operations ledger, refund automation, and agent observability console.",
};

function getBgFrames(): string[] {
  const framesDir = path.join(process.cwd(), "public", "bg-frames");
  if (!fs.existsSync(framesDir)) return [];
  return fs
    .readdirSync(framesDir)
    .filter((file) => file.toLowerCase().endsWith(".png"))
    .sort((a, b) => a.localeCompare(b, undefined, { numeric: true }))
    .map((file) => `/bg-frames/${file}`);
}

export default function RootLayout({ children }: { children: ReactNode }) {
  const frames = getBgFrames();

  return (
    <html
      lang="en"
      className={`${instrumentSerif.variable} ${plusJakarta.variable} ${jetbrainsMono.variable} bg-white`}
    >
      <body className="relative min-h-screen bg-transparent font-sans text-slate-900 antialiased">
        <ScrollCanvasBackground frames={frames} />
        <CursorGlow />
        <div className="relative z-10">{children}</div>
      </body>
    </html>
  );
}

"use client";

import { ArrowDown, ChevronDown } from "lucide-react";

export function HeroSection() {
  const handleStart = () => {
    const el = document.getElementById("workspace");
    if (el) {
      el.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  };

  return (
    <section
      aria-label="OpsLedger Hero"
      className="relative flex min-h-screen flex-col items-center justify-center px-6 pb-20 pt-10 text-center"
    >
      <div className="mx-auto max-w-3xl">
        <h1 className="font-serif text-7xl font-normal italic leading-none tracking-tight text-slate-900 sm:text-8xl md:text-9xl">
          OpsLedger
        </h1>

        <p className="mx-auto mt-6 max-w-2xl text-sm font-normal leading-relaxed text-slate-600 sm:text-base">
          Policy-grounded AI support operations with transactional safety, human approvals, and
          full execution traces.
        </p>

        <div className="mt-9 flex justify-center">
          <button
            type="button"
            onClick={handleStart}
            className="group inline-flex items-center gap-2 rounded-full bg-[#0F172A] px-7 py-3 text-sm font-medium text-white shadow-sm transition-all duration-200 hover:-translate-y-0.5 hover:bg-slate-800 hover:shadow-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-slate-400"
          >
            Start Exploring
            <ArrowDown className="h-4 w-4 transition-transform duration-200 group-hover:translate-y-0.5" />
          </button>
        </div>
      </div>

      {/* Subtle scroll-down cue near bottom edge */}
      <button
        type="button"
        onClick={handleStart}
        className="absolute bottom-8 left-1/2 flex -translate-x-1/2 flex-col items-center gap-1 text-[11px] font-medium uppercase tracking-[0.18em] text-slate-400 transition-colors hover:text-slate-700"
        aria-label="Scroll to workspace"
      >
        <span>Scroll</span>
        <ChevronDown className="h-4 w-4 animate-bounce" />
      </button>
    </section>
  );
}

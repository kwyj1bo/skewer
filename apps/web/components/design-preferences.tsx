"use client";

import { useState } from "react";
import { SlidersHorizontal } from "lucide-react";

export default function DesignPreferences() {
  const [density, setDensity] = useState("comfortable");
  const [focus, setFocus] = useState(false);
  return (
    <details className="fixed bottom-4 right-4 z-40 max-sm:relative max-sm:bottom-auto max-sm:right-auto max-sm:mx-4 max-sm:mb-4 max-sm:self-end max-w-[calc(100vw-32px)] rounded-xl border border-line bg-panel shadow-lg print:hidden">
      <summary className="flex cursor-pointer list-none items-center gap-2 px-3 py-2 text-xs font-semibold text-soft">
        <SlidersHorizontal size={14} /> Display
      </summary>
      <div className="flex w-60 flex-col gap-4 border-t border-line p-4">
        <label className="flex flex-col gap-2 text-sm">
          Workspace spacing
          <select
            className="field"
            value={density}
            onChange={(e) => {
              setDensity(e.target.value);
              document.documentElement.dataset.density = e.target.value;
            }}
          >
            <option value="comfortable">Comfortable</option>
            <option value="compact">Compact</option>
          </select>
        </label>
        <label className="flex items-center justify-between gap-3 text-sm">
          Focus on content
          <input
            type="checkbox"
            checked={focus}
            onChange={(e) => {
              setFocus(e.target.checked);
              document.documentElement.dataset.focus = String(e.target.checked);
            }}
            className="accent-mint"
          />
        </label>
      </div>
    </details>
  );
}

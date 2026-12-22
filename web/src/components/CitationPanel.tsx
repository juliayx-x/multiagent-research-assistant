import { useEffect, useRef } from "react";
import type { Message } from "../types";

interface Props {
  message: Message | null;
  selected: number | null;
  onSelect(n: number): void;
}

export default function CitationPanel({ message, selected, onSelect }: Props) {
  const sources = message?.sources ?? [];
  const cited = new Set(message?.done?.cited ?? []);
  const selectedRef = useRef<HTMLLIElement>(null);

  useEffect(() => {
    selectedRef.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [selected]);

  return (
    <aside className="flex w-80 shrink-0 flex-col border-l border-slate-200 bg-white">
      <h2 className="border-b border-slate-200 p-4 text-sm font-semibold uppercase tracking-wide text-slate-500">
        Sources
      </h2>
      <ul className="flex-1 space-y-2 overflow-y-auto p-3">
        {sources.length === 0 && <li className="p-1 text-sm text-slate-400">Sources for the latest answer show up here.</li>}
        {sources.map((s) => (
          <li
            key={s.n}
            ref={selected === s.n ? selectedRef : undefined}
            onClick={() => onSelect(s.n)}
            className={`cursor-pointer rounded-lg border p-3 text-sm ${
              selected === s.n
                ? "border-indigo-500 bg-indigo-50 ring-1 ring-indigo-500"
                : "border-slate-200 hover:border-slate-300"
            }`}
          >
            <div className="flex items-center gap-2">
              <span className="flex h-5 min-w-5 items-center justify-center rounded-full bg-indigo-600 px-1 text-xs font-semibold text-white">
                {s.n}
              </span>
              <span className="break-all font-medium">{s.title}</span>
            </div>
            <div className="mt-1 text-xs text-slate-500">
              {s.pages} · match {(s.score * 100).toFixed(0)}%{cited.has(s.n) ? " · cited" : ""}
            </div>
            <p className="mt-2 line-clamp-6 text-xs leading-relaxed text-slate-600">{s.snippet}</p>
          </li>
        ))}
      </ul>
    </aside>
  );
}

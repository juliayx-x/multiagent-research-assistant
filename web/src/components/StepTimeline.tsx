import type { AgentRole, AgentStep } from "../types";

const LABEL: Record<AgentRole, { icon: string; name: string }> = {
  planner: { icon: "🧭", name: "Planner" },
  search: { icon: "🔎", name: "Search" },
  writer: { icon: "✍️", name: "Writer" },
  critic: { icon: "🧐", name: "Critic" },
  revise: { icon: "🔁", name: "Revise" },
};

/** Live list of what the agent is doing; empty in simple mode. */
export default function StepTimeline({ steps }: { steps: AgentStep[] }) {
  if (steps.length === 0) return null;
  return (
    <ol aria-label="Agent steps" className="mb-3 space-y-1 border-b border-slate-100 pb-3 text-sm">
      {steps.map((s) => (
        <li key={s.id} className="flex items-baseline gap-2">
          <span aria-hidden>{LABEL[s.role].icon}</span>
          <span className="w-16 shrink-0 font-medium text-slate-600">{LABEL[s.role].name}</span>
          <span className={`min-w-0 flex-1 truncate ${s.status === "error" ? "text-red-600" : "text-slate-500"}`} title={s.detail}>
            {s.detail}
          </span>
          <span className="shrink-0 text-xs text-slate-400">
            {s.status === "start" ? <span className="animate-pulse">running…</span> : `${(s.ms / 1000).toFixed(1)} s`}
          </span>
        </li>
      ))}
    </ol>
  );
}

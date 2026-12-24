import { useEffect, useRef, useState } from "react";
import type { Message, QueryMode } from "../types";
import AnswerText from "./AnswerText";
import StepTimeline from "./StepTimeline";

interface Props {
  messages: Message[];
  busy: boolean;
  mode: QueryMode;
  onMode(mode: QueryMode): void;
  selected: { messageId: number; n: number } | null;
  onAsk(question: string): void;
  onStop(): void;
  onSelect(messageId: number, n: number): void;
}

export default function ChatPanel({ messages, busy, mode, onMode, selected, onAsk, onStop, onSelect }: Props) {
  const [question, setQuestion] = useState("");
  const bottom = useRef<HTMLDivElement>(null);

  useEffect(() => {
    bottom.current?.scrollIntoView({ block: "end" });
  }, [messages]);

  function submit(e: React.FormEvent) {
    e.preventDefault();
    const q = question.trim();
    if (!q || busy) return;
    setQuestion("");
    onAsk(q);
  }

  return (
    <main className="flex min-w-0 flex-1 flex-col">
      <div className="flex-1 space-y-6 overflow-y-auto p-6">
        {messages.length === 0 && (
          <p className="mt-16 text-center text-slate-400">Ask a question about your documents.</p>
        )}
        {messages.map((m) => (
          <div key={m.id} className="mx-auto max-w-3xl space-y-3">
            <div className="ml-auto w-fit max-w-[85%] rounded-2xl bg-indigo-600 px-4 py-2 text-white">{m.question}</div>
            <div className="rounded-2xl border border-slate-200 bg-white px-4 py-3 shadow-sm">
              <StepTimeline steps={m.steps} />
              {m.answer ? (
                <AnswerText
                  text={m.answer}
                  sourceCount={m.sources.length}
                  selected={selected?.messageId === m.id ? selected.n : null}
                  onSelect={(n) => onSelect(m.id, n)}
                />
              ) : (
                m.streaming && m.steps.length === 0 && <p className="text-slate-400">Searching and thinking…</p>
              )}
              {m.streaming && m.answer && <span className="ml-0.5 inline-block animate-pulse">▍</span>}
              {m.stopped && <p className="mt-2 text-sm text-slate-400">Stopped.</p>}
              {m.error && <p className="mt-2 text-sm text-red-600">Error: {m.error}</p>}
              {m.done && (
                <p className="mt-3 text-xs text-slate-400">
                  {(m.done.latency_ms / 1000).toFixed(1)} s · {m.done.tokens_in} tokens in · {m.done.tokens_out} tokens
                  out{m.done.steps ? ` · ${m.done.steps} steps${m.done.revised ? " · revised" : ""}` : ""}
                </p>
              )}
            </div>
          </div>
        ))}
        <div ref={bottom} />
      </div>

      <form onSubmit={submit} className="border-t border-slate-200 bg-white p-4">
        <div className="mx-auto flex max-w-3xl gap-2">
          <div role="group" aria-label="Answer mode" className="flex shrink-0 overflow-hidden rounded-lg border border-slate-300 text-sm">
            {(["agent", "simple"] as const).map((value) => (
              <button
                key={value}
                type="button"
                aria-pressed={mode === value}
                disabled={busy}
                title={value === "agent" ? "Plan, search several times, write, then self-check" : "One search, one answer"}
                onClick={() => onMode(value)}
                className={`px-3 capitalize ${mode === value ? "bg-indigo-50 font-medium text-indigo-700" : "text-slate-500 hover:bg-slate-50"}`}
              >
                {value}
              </button>
            ))}
          </div>
          <input
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="Ask about your documents…"
            className="flex-1 rounded-lg border border-slate-300 px-3 py-2 focus:border-indigo-500 focus:outline-none"
          />
          {busy ? (
            <button
              type="button"
              onClick={onStop}
              className="rounded-lg bg-slate-700 px-4 py-2 font-medium text-white hover:bg-slate-800"
            >
              Stop
            </button>
          ) : (
            <button
              type="submit"
              disabled={!question.trim()}
              className="rounded-lg bg-indigo-600 px-4 py-2 font-medium text-white hover:bg-indigo-700 disabled:opacity-40"
            >
              Ask
            </button>
          )}
        </div>
      </form>
    </main>
  );
}

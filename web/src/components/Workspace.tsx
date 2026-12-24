import { useCallback, useEffect, useRef, useState } from "react";
import { deleteDocument, listDocuments, streamQuery, uploadDocument } from "../api";
import ChatPanel from "./ChatPanel";
import CitationPanel from "./CitationPanel";
import DocumentsPanel from "./DocumentsPanel";
import type { AgentStep, Doc, Message, QueryMode } from "../types";

const POLL_MS = 2000;

interface Props {
  email: string;
  onLogout(): void;
}

export default function Workspace({ email, onLogout }: Props) {
  const [docs, setDocs] = useState<Doc[]>([]);
  const [docError, setDocError] = useState<string | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [selected, setSelected] = useState<{ messageId: number; n: number } | null>(null);
  const [mode, setMode] = useState<QueryMode>("agent");
  const abort = useRef<AbortController | null>(null);
  const nextId = useRef(1);

  const refresh = useCallback(async () => {
    try {
      setDocs(await listDocuments());
    } catch (err) {
      setDocError(err instanceof Error ? err.message : String(err));
    }
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  // poll while anything is still being processed
  const working = docs.some((d) => d.status === "pending" || d.status === "processing");
  useEffect(() => {
    if (!working) return;
    const timer = setInterval(refresh, POLL_MS);
    return () => clearInterval(timer);
  }, [working, refresh]);

  async function upload(files: File[]) {
    setDocError(null);
    for (const file of files) {
      try {
        await uploadDocument(file);
      } catch (err) {
        setDocError(`${file.name}: ${err instanceof Error ? err.message : String(err)}`);
      }
    }
    refresh();
  }

  async function remove(doc: Doc) {
    if (!window.confirm(`Delete ${doc.title}?`)) return;
    try {
      await deleteDocument(doc.id);
    } catch (err) {
      setDocError(err instanceof Error ? err.message : String(err));
    }
    refresh();
  }

  // a step arrives as "start" then "done"/"error" with the same id; a revision rewrites the draft
  function applyStep(m: Message, step: AgentStep): Message {
    const known = m.steps.some((s) => s.id === step.id);
    const steps = known ? m.steps.map((s) => (s.id === step.id ? step : s)) : [...m.steps, step];
    return step.role === "revise" && step.status === "start" ? { ...m, steps, answer: "" } : { ...m, steps };
  }

  function update(id: number, change: (m: Message) => Message) {
    setMessages((all) => all.map((m) => (m.id === id ? change(m) : m)));
  }

  async function ask(question: string) {
    const id = nextId.current++;
    const controller = new AbortController();
    abort.current = controller;
    setSelected(null);
    setMessages((all) => [
      ...all,
      { id, question, answer: "", sources: [], steps: [], done: null, error: null, streaming: true, stopped: false },
    ]);
    await streamQuery(question, mode, controller.signal, {
      onStep: (step) => update(id, (m) => applyStep(m, step)),
      onSources: (sources) => update(id, (m) => ({ ...m, sources })),
      onToken: (text) => update(id, (m) => ({ ...m, answer: m.answer + text })),
      onDone: (done) => update(id, (m) => ({ ...m, done })),
      onError: (error) => update(id, (m) => ({ ...m, error })),
    });
    update(id, (m) => ({ ...m, streaming: false, stopped: controller.signal.aborted }));
    abort.current = null;
  }

  const busy = messages.some((m) => m.streaming);
  const active =
    messages.find((m) => m.id === selected?.messageId) ?? [...messages].reverse().find((m) => m.sources.length) ?? null;

  return (
    <div className="flex h-full">
      <DocumentsPanel docs={docs} error={docError} email={email} onUpload={upload} onDelete={remove} onLogout={onLogout} />
      <ChatPanel
        messages={messages}
        busy={busy}
        mode={mode}
        onMode={setMode}
        selected={selected}
        onAsk={ask}
        onStop={() => abort.current?.abort()}
        onSelect={(messageId, n) => setSelected({ messageId, n })}
      />
      <CitationPanel
        message={active}
        selected={active && selected?.messageId === active.id ? selected.n : null}
        onSelect={(n) => active && setSelected({ messageId: active.id, n })}
      />
    </div>
  );
}

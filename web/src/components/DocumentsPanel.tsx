import { useRef, useState } from "react";
import type { Doc, DocStatus } from "../types";

const BADGE: Record<DocStatus, string> = {
  pending: "bg-slate-200 text-slate-700",
  processing: "bg-amber-100 text-amber-800",
  ready: "bg-emerald-100 text-emerald-800",
  failed: "bg-red-100 text-red-800",
};

interface Props {
  docs: Doc[];
  error: string | null;
  email: string;
  onUpload(files: File[]): void;
  onDelete(doc: Doc): void;
  onLogout(): void;
}

export default function DocumentsPanel({ docs, error, email, onUpload, onDelete, onLogout }: Props) {
  const input = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);

  function pick(list: FileList | null) {
    const files = Array.from(list ?? []);
    if (files.length) onUpload(files);
  }

  return (
    <aside className="flex w-72 shrink-0 flex-col border-r border-slate-200 bg-white">
      <div className="border-b border-slate-200 p-4">
        <h2 className="mb-3 text-sm font-semibold uppercase tracking-wide text-slate-500">Documents</h2>
        <div
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragging(false);
            pick(e.dataTransfer.files);
          }}
          className={`rounded-lg border-2 border-dashed p-4 text-center text-sm ${
            dragging ? "border-indigo-400 bg-indigo-50" : "border-slate-300"
          }`}
        >
          <p className="mb-2 text-slate-500">Drop PDFs here</p>
          <button
            onClick={() => input.current?.click()}
            className="rounded-md bg-indigo-600 px-3 py-1.5 font-medium text-white hover:bg-indigo-700"
          >
            Upload PDF
          </button>
          <input
            ref={input}
            type="file"
            accept="application/pdf,.pdf"
            multiple
            hidden
            onChange={(e) => {
              pick(e.target.files);
              e.target.value = "";
            }}
          />
        </div>
        {error && <p className="mt-2 text-sm text-red-600">{error}</p>}
      </div>

      <ul className="flex-1 divide-y divide-slate-100 overflow-y-auto">
        {docs.length === 0 && <li className="p-4 text-sm text-slate-400">No documents yet.</li>}
        {docs.map((doc) => (
          <li key={doc.id} className="group p-3 text-sm">
            <div className="flex items-start justify-between gap-2">
              <span className="break-all font-medium" title={doc.title}>
                {doc.title}
              </span>
              <button
                onClick={() => onDelete(doc)}
                title="Delete"
                aria-label={`Delete ${doc.title}`}
                className="text-slate-300 hover:text-red-600"
              >
                ×
              </button>
            </div>
            <div className="mt-1 flex items-center gap-2 text-xs text-slate-500">
              <span className={`rounded-full px-2 py-0.5 font-medium ${BADGE[doc.status]}`}>{doc.status}</span>
              {doc.status === "ready" && (
                <span>
                  {doc.page_count} pages · {doc.chunk_count} chunks
                </span>
              )}
            </div>
            {doc.error && <p className="mt-1 text-xs text-red-600">{doc.error}</p>}
          </li>
        ))}
      </ul>

      <div className="flex items-center justify-between gap-2 border-t border-slate-200 p-3 text-sm">
        <span className="truncate text-slate-600" title={email}>
          {email}
        </span>
        <button onClick={onLogout} className="shrink-0 text-indigo-600 hover:underline">
          Sign out
        </button>
      </div>
    </aside>
  );
}

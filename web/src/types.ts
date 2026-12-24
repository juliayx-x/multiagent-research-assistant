export type DocStatus = "pending" | "processing" | "ready" | "failed";

export interface Doc {
  id: string;
  title: string;
  status: DocStatus;
  error: string | null;
  page_count: number | null;
  chunk_count: number;
  created_at: string;
}

export interface Source {
  n: number;
  document_id: string | null;
  title: string;
  pages: string;
  snippet: string;
  score: number;
}

export interface DoneInfo {
  cited: number[];
  tokens_in: number;
  tokens_out: number;
  latency_ms: number;
  run_id: string | null;
  steps?: number; // agent mode only
  revised?: boolean;
}

export type AgentRole = "planner" | "search" | "writer" | "critic" | "revise";
export type QueryMode = "agent" | "simple";

export interface AgentStep {
  id: number;
  role: AgentRole;
  status: "start" | "done" | "error";
  detail: string;
  ms: number;
}

export interface Message {
  id: number;
  question: string;
  answer: string;
  sources: Source[];
  steps: AgentStep[];
  done: DoneInfo | null;
  error: string | null;
  streaming: boolean;
  stopped: boolean;
}

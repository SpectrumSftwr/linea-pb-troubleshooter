const API_URL = import.meta.env.VITE_API_URL ?? "http://localhost:8000";

export type ChatRequest = {
  message: string;
  version?: string | null;
  pending_query?: string | null;
};

export type Citation = {
  title: string;
  version: string | null;
  doc_type: string;
  page_start: number;
  page_end: number;
  section: string;
  snippet: string;
  match_type: "exact" | "semantic";
};

export type ChatResponse = {
  reply: string;
  version: string | null;
  needs_version: boolean;
  blocked: boolean; // rejected as malformed or a prompt-injection attempt
  suggestions: string[];
  citations: Citation[];
};

export async function getSuggestions(): Promise<string[]> {
  const res = await fetch(`${API_URL}/api/suggestions`);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

export async function sendChat(req: ChatRequest): Promise<ChatResponse> {
  const res = await fetch(`${API_URL}/api/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(req),
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

import type { AgentTraceEvent } from "@/app/types";

export interface ChatRequest {
  session_id: string;
  message: string;
}

export interface ChatResponse {
  session_id: string;
  reply: string;
  status: "queued" | "running" | "waiting_review" | "blocked" | "completed";
  mode: "openai";
  trace: AgentTraceEvent[];
}

type ChatResult = ChatResponse | { error: string };

export async function sendChatMessage(
  request: ChatRequest,
  onProgress?: (event: AgentTraceEvent) => void,
): Promise<ChatResult> {
  const response = await fetch("/api/chat", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: onProgress ? "application/x-ndjson" : "application/json",
    },
    body: JSON.stringify(request),
  });
  if (!response.ok) return { error: await response.text() };
  if (!response.headers.get("content-type")!.includes("application/x-ndjson")) {
    return response.json();
  }

  const reader = response.body!.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let result: ChatResult | undefined;

  function consume(line: string) {
    if (!line.trim()) return;
    const event = JSON.parse(line);
    if (event.type === "progress") onProgress!(event.event);
    if (event.type === "result") result = event.result;
    if (event.type === "error") result = { error: event.error };
  }

  try {
    while (true) {
      const { value, done } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      const lines = buffer.split("\n");
      buffer = lines.pop()!;
      for (const line of lines) consume(line);
      if (done) break;
    }
    consume(buffer);
  } finally {
    try {
      await reader.cancel();
    } finally {
      reader.releaseLock();
    }
  }
  if (result === undefined) return { error: "The research connection ended before a final result." };
  return result;
}

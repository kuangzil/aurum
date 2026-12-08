export const maxDuration = 120;

export async function POST(request: Request) {
  const body = await request.json();
  const streaming = request.headers.get("accept")?.includes("application/x-ndjson");
  const response = await fetch(new URL("/chat", process.env.RESEARCH_API_URL), {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: streaming ? "application/x-ndjson" : "application/json" },
    body: JSON.stringify(body),
    cache: "no-store",
    signal: AbortSignal.any([request.signal, AbortSignal.timeout(110_000)]),
  });
  return new Response(response.body, {
    status: response.status,
    headers: {
      "Content-Type": response.headers.get("content-type")!,
      "Cache-Control": "no-store",
      "X-Accel-Buffering": "no",
    },
  });
}

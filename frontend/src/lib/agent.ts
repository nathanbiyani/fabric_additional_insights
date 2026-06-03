export interface StreamCallbacks {
  onReasoning: (text: string) => void;
  onToolCall: (name: string, callId: string, args: string) => void;
  onToolResult: (callId: string, output: string) => void;
  onDelta: (text: string) => void;
  onComplete: () => void;
  onError: (error: string) => void;
}

export interface HistoryEntry {
  role: 'user' | 'assistant';
  content: string;
}

export async function streamAgentResponse(
  input: string,
  history: HistoryEntry[],
  callbacks: StreamCallbacks,
): Promise<void> {
  const { onDelta, onComplete, onError } = callbacks;

  try {
    const response = await fetch('/api/agent', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ input, history, stream: true }),
    });

    if (!response.ok) {
      const text = await response.text();
      onError(`HTTP ${response.status}: ${text.slice(0, 300)}`);
      return;
    }

    const ct = response.headers.get('content-type') || '';

    if (ct.includes('text/event-stream') && response.body) {
      await consumeSSE(response.body, callbacks);
    } else {
      // Non-streaming fallback
      const data = await response.json();
      onDelta(extractText(data));
    }

    onComplete();
  } catch (err: unknown) {
    onError(err instanceof Error ? err.message : 'Unknown error');
  }
}

async function consumeSSE(
  body: ReadableStream<Uint8Array>,
  cb: StreamCallbacks,
): Promise<void> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let gotDeltas = false;

  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });

      const parts = buffer.split('\n\n');
      buffer = parts.pop() || '';

      for (const part of parts) {
        let data = '';
        for (const line of part.split('\n')) {
          if (line.startsWith('data: ')) data += line.slice(6);
        }
        if (!data) continue;

        try {
          const evt = JSON.parse(data);
          handleEvent(evt, cb, { gotDeltas });
          if (evt.type === 'response.output_text.delta') gotDeltas = true;
        } catch {
          /* non-JSON — skip */
        }
      }
    }
  } finally {
    reader.releaseLock();
  }
}

function handleEvent(
  evt: Record<string, unknown>,
  cb: StreamCallbacks,
  state: { gotDeltas: boolean },
): void {
  const type = evt.type as string;

  // Reasoning — text arrives in the .done event, not .added (summary is empty on add)
  if (type === 'response.reasoning_summary_text.done' && typeof evt.text === 'string') {
    cb.onReasoning(evt.text);
  }

  // Function call output — arrives on output_item.added with full output
  if (type === 'response.output_item.added') {
    const item = evt.item as Record<string, unknown> | undefined;
    if (!item) return;

    if (item.type === 'function_call_output') {
      cb.onToolResult(
        (item.call_id as string) || '',
        (item.output as string) || '',
      );
    }
  }

  // Function call — use arguments.done to get complete name + args (avoids duplicate from output_item.added)
  if (type === 'response.function_call_arguments.done') {
    cb.onToolCall(
      (evt.name as string) || '',
      (evt.item_id as string) || '',
      (evt.arguments as string) || '',
    );
  }

  // Text streaming
  if (type === 'response.output_text.delta' && typeof evt.delta === 'string') {
    cb.onDelta(evt.delta);
  }

  // Fallback: full text when no deltas received
  if (type === 'response.output_text.done' && !state.gotDeltas && typeof evt.text === 'string') {
    cb.onDelta(evt.text);
  }
}

function extractText(data: Record<string, unknown>): string {
  const output = data.output as Array<Record<string, unknown>> | undefined;
  if (!output) return JSON.stringify(data, null, 2);

  const texts: string[] = [];
  for (const item of output) {
    const content = item.content as Array<Record<string, unknown>> | undefined;
    if (content) {
      for (const part of content) {
        if (typeof part.text === 'string') texts.push(part.text);
      }
    }
  }
  return texts.join('\n') || JSON.stringify(data, null, 2);
}

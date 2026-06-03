import { useState, useCallback } from 'react';
import ChatWindow from './components/ChatWindow';
import InputBar from './components/InputBar';
import { streamAgentResponse } from './lib/agent';

export interface AgentStep {
  id: string;
  type: 'reasoning' | 'tool_call' | 'tool_result';
  content: string;
  toolName?: string;
  callId?: string;
}

export interface Message {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  steps: AgentStep[];
  isStreaming?: boolean;
}

export default function App() {
  const [messages, setMessages] = useState<Message[]>([]);
  const [isLoading, setIsLoading] = useState(false);

  const handleSend = useCallback(
    async (input: string) => {
      const userMsg: Message = {
        id: crypto.randomUUID(),
        role: 'user',
        content: input,
        steps: [],
      };

      const asstId = crypto.randomUUID();
      const asstMsg: Message = {
        id: asstId,
        role: 'assistant',
        content: '',
        steps: [],
        isStreaming: true,
      };

      setMessages((prev) => [...prev, userMsg, asstMsg]);
      setIsLoading(true);

      // Build conversation history from completed messages (answers only, no tool calls)
      const history = messages
        .filter((m) => !m.isStreaming && m.content)
        .map((m) => ({ role: m.role, content: m.content }));

      await streamAgentResponse(input, history, {
        onReasoning(text) {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === asstId
                ? {
                    ...m,
                    steps: [
                      ...m.steps,
                      { id: crypto.randomUUID(), type: 'reasoning', content: text },
                    ],
                  }
                : m,
            ),
          );
        },
        onToolCall(name, callId, args) {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === asstId
                ? {
                    ...m,
                    steps: [
                      ...m.steps,
                      {
                        id: crypto.randomUUID(),
                        type: 'tool_call',
                        toolName: name,
                        callId,
                        content: args,
                      },
                    ],
                  }
                : m,
            ),
          );
        },
        onToolResult(callId, output) {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === asstId
                ? {
                    ...m,
                    steps: [
                      ...m.steps,
                      {
                        id: crypto.randomUUID(),
                        type: 'tool_result',
                        callId,
                        content: output,
                      },
                    ],
                  }
                : m,
            ),
          );
        },
        onDelta(delta) {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === asstId ? { ...m, content: m.content + delta } : m,
            ),
          );
        },
        onComplete() {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === asstId ? { ...m, isStreaming: false } : m,
            ),
          );
          setIsLoading(false);
        },
        onError(error) {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === asstId
                ? { ...m, content: `Error: ${error}`, isStreaming: false }
                : m,
            ),
          );
          setIsLoading(false);
        },
      });
    },
    [],
  );

  return (
    <div className="flex flex-col h-screen">
      <header className="flex-none bg-white border-b border-slate-200 px-6 py-4 shadow-sm">
        <div className="max-w-3xl mx-auto flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-lg bg-indigo-600 flex items-center justify-center text-white text-sm font-bold">
              AI
            </div>
            <div>
              <h1 className="text-lg font-semibold text-slate-900">
                Additional Insights
              </h1>
              <p className="text-xs text-slate-500">
                Fabric + Foundry analytics agent
              </p>
            </div>
          </div>
          {messages.length > 0 && (
            <button
              onClick={() => setMessages([])}
              className="text-sm text-slate-500 hover:text-slate-700 border border-slate-300 hover:border-slate-400 rounded-lg px-3 py-1.5 transition-colors"
            >
              New Chat
            </button>
          )}
        </div>
      </header>

      <ChatWindow messages={messages} />

      <InputBar onSend={handleSend} disabled={isLoading} />
    </div>
  );
}

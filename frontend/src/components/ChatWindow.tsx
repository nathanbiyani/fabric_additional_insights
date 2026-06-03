import { useEffect, useRef } from 'react';
import type { Message } from '../App';
import MessageBubble from './MessageBubble';

interface Props {
  messages: Message[];
}

export default function ChatWindow({ messages }: Props) {
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages]);

  return (
    <main className="flex-1 overflow-y-auto px-4 py-6">
      <div className="max-w-3xl mx-auto space-y-4">
        {messages.length === 0 && (
          <div className="text-center text-slate-400 mt-32 select-none">
            <p className="text-5xl mb-4">💡</p>
            <p className="text-lg font-medium text-slate-500">
              Ask a question about your data
            </p>
            <p className="text-sm mt-2 max-w-md mx-auto">
              Try &ldquo;What are total sales by country?&rdquo; or
              &ldquo;Show me revenue trends for Australia&rdquo;
            </p>
          </div>
        )}

        {messages.map((msg) => (
          <MessageBubble key={msg.id} message={msg} />
        ))}

        <div ref={bottomRef} />
      </div>
    </main>
  );
}

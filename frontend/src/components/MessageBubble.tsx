import { useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import type { Message, AgentStep } from '../App';

interface Props {
  message: Message;
}

function TypingIndicator() {
  return (
    <div className="flex items-center gap-1.5 px-1 py-1">
      <span className="typing-dot w-2 h-2 bg-slate-400 rounded-full" />
      <span className="typing-dot w-2 h-2 bg-slate-400 rounded-full" />
      <span className="typing-dot w-2 h-2 bg-slate-400 rounded-full" />
    </div>
  );
}

function StepCard({ step, allSteps }: { step: AgentStep; allSteps: AgentStep[] }) {
  const [expanded, setExpanded] = useState(false);

  if (step.type === 'reasoning') {
    return (
      <div className="flex items-start gap-2 text-xs text-slate-500 bg-slate-50 rounded-lg px-3 py-2">
        <span className="mt-0.5">🧠</span>
        <p className="italic leading-relaxed">{step.content}</p>
      </div>
    );
  }

  if (step.type === 'tool_call') {
    const isGuardrail = step.toolName?.startsWith('content_safety_');
    const stage = step.toolName === 'content_safety_input' ? 'Input' : 'Output';

    if (isGuardrail) {
      let categories: string[] = [];
      let threshold = 4;
      try {
        const parsed = JSON.parse(step.content);
        categories = parsed.categories || [];
        threshold = parsed.threshold ?? 4;
      } catch { /* keep defaults */ }

      // Find the matching result — guardrails use well-known call_ids that
      // differ from the platform-generated item_id stored on the tool_call step,
      // so match by the canonical guardrail id instead.
      const guardrailCallId = `guardrail_${stage.toLowerCase()}`;
      const resultStep = allSteps.find(
        (s) => s.type === 'tool_result' && (s.callId === step.callId || s.callId === guardrailCallId),
      );
      let status = 'checking…';
      let scores: Record<string, number> = {};
      let blockedCategory = '';
      if (resultStep) {
        try {
          const r = JSON.parse(resultStep.content);
          status = r.status === 'passed' ? '✓ Passed' : '✗ Blocked';
          scores = r.scores || {};
          blockedCategory = r.blocked_category || '';
        } catch { status = 'done'; }
      }
      const passed = status === '✓ Passed';

      return (
        <div className={`text-xs rounded-lg px-3 py-2 ${
          passed
            ? 'bg-emerald-50 border border-emerald-100 text-emerald-700'
            : 'bg-red-50 border border-red-100 text-red-700'
        }`}>
          <div className="flex items-center gap-2">
            <span>🛡️</span>
            <span className="font-medium">Content Safety ({stage})</span>
            <span className="ml-auto font-medium">{status}</span>
          </div>
          {Object.keys(scores).length > 0 && (
            <div className="flex items-center gap-3 mt-1.5 ml-6 text-slate-500 flex-wrap">
              {categories.map((cat) => {
                const score = scores[cat] ?? 0;
                const isTriggered = !passed && cat === blockedCategory;
                const isJailbreak = cat === 'Jailbreak';
                const label = isJailbreak
                  ? (score ? 'detected' : 'none')
                  : `${score}/${threshold}`;
                return (
                  <span
                    key={cat}
                    className={isTriggered ? 'text-red-600 font-semibold' : ''}
                  >
                    {cat}: {label}
                    {isTriggered && ' ⚠'}
                  </span>
                );
              })}
            </div>
          )}
        </div>
      );
    }

    // --- Tool-aware formatting for args ---
    let prettyArgs = step.content;
    let argsSummary = '';
    try {
      const parsed = JSON.parse(step.content);

      if (step.toolName === 'run_subgroup_comparison' && parsed.generate_dax_result) {
        // Parse the nested blob and show a human-friendly summary
        try {
          const blob = typeof parsed.generate_dax_result === 'string'
            ? JSON.parse(parsed.generate_dax_result)
            : parsed.generate_dax_result;
          const metric = blob.metric || 'metric';
          const dim = blob.primary_dimension || '?';
          const filters = blob.filters && Object.keys(blob.filters).length > 0
            ? Object.entries(blob.filters).map(([k, v]) => `${k} = ${v}`).join(', ')
            : null;
          const dims = (parsed.comparison_dimensions || []).join(', ');
          argsSummary = `${metric} by ${dim}` + (filters ? ` (${filters})` : '');
          prettyArgs = `Metric:       ${metric}\nDimension:    ${dim}`
            + (filters ? `\nFilters:      ${filters}` : '')
            + `\nCompare by:   ${dims}`;
        } catch {
          prettyArgs = JSON.stringify(parsed, null, 2);
        }
      } else {
        prettyArgs = JSON.stringify(parsed, null, 2);
      }
    } catch { /* keep as-is */ }

    return (
      <div className="border border-slate-200 rounded-lg overflow-hidden text-xs">
        <button
          onClick={() => setExpanded((v) => !v)}
          className="flex items-center gap-2 w-full px-3 py-2 bg-slate-50 hover:bg-slate-100 transition-colors text-left"
        >
          <span>🔧</span>
          <span className="font-mono font-medium text-indigo-700">{step.toolName}</span>
          {argsSummary && (
            <span className="text-slate-500 truncate ml-1">{argsSummary}</span>
          )}
          <span className="ml-auto text-slate-400">{expanded ? '▲' : '▼'}</span>
        </button>
        {expanded && (
          <pre className="px-3 py-2 bg-white text-slate-600 overflow-x-auto whitespace-pre-wrap break-words">
            {prettyArgs}
          </pre>
        )}
      </div>
    );
  }

  if (step.type === 'tool_result') {
    // Hide guardrail results — already shown inline on the guardrail card
    if (step.callId?.startsWith('guardrail_')) return null;

    let displayContent = step.content;
    let summary = '';
    try {
      const parsed = JSON.parse(step.content);
      if (Array.isArray(parsed) && parsed.length > 0 && parsed[0].dimension) {
        // Outlier array from run_subgroup_comparison
        summary = `${parsed.length} outlier${parsed.length !== 1 ? 's' : ''} found`;
        displayContent = parsed
          .map(
            (o: Record<string, unknown>) =>
              `${o.dimension} → ${o.value}: ${Number(o.metric_value).toLocaleString()} (z=${o.z_score}, ${Number(o.pct_deviation) > 0 ? '+' : ''}${o.pct_deviation}% vs mean)`,
          )
          .join('\n');
      } else if (typeof parsed === 'object' && parsed.dax_query) {
        // generate_dax result — show metric, dimensions, filters (skip raw DAX)
        displayContent = [
          parsed.metric && `Metric:     ${parsed.metric}`,
          parsed.primary_dimension && `Dimension:  ${parsed.primary_dimension}`,
          parsed.all_dimensions && parsed.all_dimensions.length > 1
            && `All dims:   ${parsed.all_dimensions.join(', ')}`,
          parsed.filters && Object.keys(parsed.filters).length > 0
            && `Filters:    ${Object.entries(parsed.filters).map(([k, v]) => `${k} = ${v}`).join(', ')}`,
        ].filter(Boolean).join('\n');
        summary = `${parsed.metric || 'Query'} by ${parsed.primary_dimension || '?'}`;
      } else if (typeof parsed === 'object') {
        displayContent = JSON.stringify(parsed, null, 2);
      }
    } catch {
      /* keep as-is */
    }

    const preview = summary || (displayContent.length > 200
      ? displayContent.slice(0, 200) + '…'
      : displayContent);

    return (
      <div className="text-xs text-slate-500 bg-emerald-50 border border-emerald-100 rounded-lg px-3 py-2">
        <button
          onClick={() => setExpanded((v) => !v)}
          className="flex items-center gap-2 w-full text-left"
        >
          <span>✅</span>
          <span className="truncate">{expanded ? '' : preview}</span>
          <span className="ml-auto text-slate-400 flex-none">{expanded ? '▲' : '▼'}</span>
        </button>
        {expanded && (
          <pre className="mt-2 text-slate-600 overflow-x-auto whitespace-pre-wrap break-words">
            {displayContent}
          </pre>
        )}
      </div>
    );
  }

  return null;
}

export default function MessageBubble({ message }: Props) {
  if (message.role === 'user') {
    return (
      <div className="flex justify-end">
        <div className="bg-indigo-600 text-white rounded-2xl rounded-br-sm px-4 py-2.5 max-w-[80%] shadow-sm">
          <p className="whitespace-pre-wrap text-sm">{message.content}</p>
        </div>
      </div>
    );
  }

  const hasSteps = message.steps.length > 0;
  const showTyping = message.isStreaming && !message.content && !hasSteps;

  return (
    <div className="flex justify-start">
      <div className="bg-white border border-slate-200 rounded-2xl rounded-bl-sm px-5 py-3.5 max-w-[85%] shadow-sm space-y-3">
        {/* Reasoning & tool call steps */}
        {hasSteps && (
          <div className="space-y-2">
            {message.steps.map((step) => (
              <StepCard key={step.id} step={step} allSteps={message.steps} />
            ))}
          </div>
        )}

        {/* Typing indicator */}
        {showTyping && <TypingIndicator />}

        {/* Waiting for answer after steps */}
        {message.isStreaming && hasSteps && !message.content && (
          <TypingIndicator />
        )}

        {/* Final answer */}
        {message.content && (
          <>
            {hasSteps && <hr className="border-slate-100" />}
            <div className="agent-markdown text-sm text-slate-800 leading-relaxed">
              <ReactMarkdown remarkPlugins={[remarkGfm]}>
                {message.content}
              </ReactMarkdown>
            </div>
          </>
        )}
      </div>
    </div>
  );
}

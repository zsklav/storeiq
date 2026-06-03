import { useState } from "react";
import { FiCpu, FiSend } from "react-icons/fi";
import { Card, Badge } from "./ui";
import { api, type Insight } from "../api";

const SUGGESTIONS = [
  "What was the busiest hour?",
  "How is billing doing?",
  "Which zone is most popular?",
  "Any anomalies?",
];

export function AskStoreIQ({ storeId, summary }: { storeId: string | null; summary?: Insight }) {
  const [q, setQ] = useState("");
  const [ans, setAns] = useState<Insight | null>(null);
  const [loading, setLoading] = useState(false);

  async function ask(question: string) {
    if (!question.trim()) return;
    setLoading(true);
    setQ(question);
    try {
      setAns(await api.ask(question, storeId));
    } catch {
      setAns({ answer: "Could not reach the AI endpoint.", source: "template" });
    } finally {
      setLoading(false);
    }
  }

  return (
    <Card title="Ask StoreIQ" icon={FiCpu} className="col-span-2">
      {summary?.summary && (
        <div className="mb-4">
          <div className="flex items-center gap-2 mb-1">
            <span className="text-xs text-white/50">Daily briefing</span>
            <Badge tone={summary.source === "llm" ? "green" : "brand"}>
              {summary.source === "llm" ? "Claude" : "rule-based"}
            </Badge>
          </div>
          <p className="text-sm text-white/85 leading-relaxed bg-ink-600/50 rounded-lg p-3">{summary.summary}</p>
        </div>
      )}

      <div className="flex gap-2">
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && ask(q)}
          placeholder="Ask about footfall, zones, queue, conversion, anomalies…"
          className="flex-1 bg-ink-800 border border-ink-500 rounded-xl px-4 py-2.5 text-sm outline-none focus:border-brand-500"
        />
        <button onClick={() => ask(q)} disabled={loading}
                className="bg-brand-600 hover:bg-brand-500 disabled:opacity-50 rounded-xl px-4 flex items-center gap-2 text-sm font-medium transition">
          <FiSend /> {loading ? "…" : "Ask"}
        </button>
      </div>

      <div className="flex flex-wrap gap-2 mt-2">
        {SUGGESTIONS.map((s) => (
          <button key={s} onClick={() => ask(s)}
                  className="text-[11px] text-brand-300 bg-brand-600/15 hover:bg-brand-600/30 rounded-full px-3 py-1 transition">
            {s}
          </button>
        ))}
      </div>

      {ans?.answer && (
        <div className="mt-3 bg-emerald-500/10 border border-emerald-500/20 rounded-xl p-3">
          <p className="text-sm text-white/90">{ans.answer}</p>
          <span className="text-[11px] text-white/40">via {ans.source === "llm" ? "Claude" : "rule-based"}</span>
        </div>
      )}
    </Card>
  );
}

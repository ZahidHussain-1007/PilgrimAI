"use client";

import { useEffect, useRef, useState } from "react";
import { useChat } from "../../hooks/useChat";
import { useT } from "../../lib/i18n";

/**
 * In-page chat for a saved itinerary.
 *
 * Lets a traveller ask questions about the plan they are looking at without
 * losing their place by navigating to /chat. It deliberately reuses the
 * existing chat pipeline (useChat -> /api/chat -> multiagent backend) rather
 * than opening a second transport, so answers stay evidence-labelled and
 * share the same conversation storage as the full chat page.
 *
 * The itinerary job id is sent as the opening context so the backend can
 * ground answers in this plan. If the backend cannot use it, the message is
 * still a normal chat turn — nothing here can break the itinerary page.
 */
export function ItineraryChat({
  jobId,
  title,
  templeName,
}: {
  jobId: string;
  title?: string;
  templeName?: string;
}) {
  const { t } = useT();
  const { messages, loading, error, send, retry } = useChat();
  const [draft, setDraft] = useState("");
  const [open, setOpen] = useState(false);
  const scroller = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = scroller.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages, loading]);

  const contextLine = [
    title ? `Itinerary: ${title}` : "",
    templeName ? `Primary temple: ${templeName}` : "",
    jobId ? `Plan id: ${jobId}` : "",
  ]
    .filter(Boolean)
    .join("\n");

  const ask = (text: string) => {
    const value = text.trim();
    if (!value || loading) return;
    // First turn carries the plan context so answers are about *this* trip.
    const payload =
      messages.length === 0 && contextLine
        ? `${value}\n\n(Context for this question —\n${contextLine})`
        : value;
    void send(payload);
    setDraft("");
  };

  const prompts = [
    "Is this plan realistic for 2 people?",
    "What should we do on the unplanned time?",
    "Which darshan timings apply?",
    "Suggest a closer hotel",
  ];

  return (
    <section
      className="rounded-2xl border border-[#e8d9c2] bg-[#fffdf9] p-5"
      data-itinerary-chat
    >
      <div className="flex items-center justify-between gap-3">
        <div className="min-w-0">
          <h2 className="font-serif text-xl">Ask about this itinerary</h2>
          <p className="mt-1 text-xs text-[#796b5d]">
            Answers are grounded in this plan. Nothing here changes the
            itinerary unless you save a new one.
          </p>
        </div>
        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          aria-expanded={open}
          className="shrink-0 rounded-full border border-[#d7b98d] px-4 py-2 text-xs font-semibold text-[#82501c]"
        >
          {open ? "Hide chat" : "Open chat"}
        </button>
      </div>

      {open && (
        <>
          <div
            ref={scroller}
            className="itinerary-horizontal mt-4 max-h-72 space-y-3 overflow-y-auto"
            aria-live="polite"
          >
            {messages.length === 0 && (
              <div className="rounded-xl bg-[#faf5ec] p-4">
                <p className="text-sm text-[#796b5d]">
                  Ask anything about this trip — timings, costs, what to skip.
                </p>
                <div className="mt-3 flex flex-wrap gap-2">
                  {prompts.map((prompt) => (
                    <button
                      key={prompt}
                      type="button"
                      onClick={() => ask(prompt)}
                      className="rounded-full border border-[#d7b98d] px-3 py-1.5 text-xs text-[#82501c]"
                    >
                      {prompt}
                    </button>
                  ))}
                </div>
              </div>
            )}
            {messages.map((message) => (
              <div
                key={message.id}
                className={
                  message.role === "user"
                    ? "ml-auto max-w-[85%] rounded-xl bg-[#b66a13] p-3 text-sm text-white"
                    : "mr-auto max-w-[85%] rounded-xl bg-[#faf5ec] p-3 text-sm"
                }
              >
                <p className="whitespace-pre-line break-words">
                  {message.content}
                </p>
                {!!message.sources?.length && (
                  <p className="mt-2 flex flex-wrap gap-2 text-xs">
                    {message.sources.map((source, index) =>
                      source.href ? (
                        <a
                          key={index}
                          href={source.href}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="underline"
                        >
                          {source.label} ↗
                        </a>
                      ) : (
                        <span key={index} className="text-[#796b5d]">
                          {source.label}
                        </span>
                      ),
                    )}
                  </p>
                )}
                {!!message.followUpQuestions?.length && (
                  <div className="mt-2 flex flex-wrap gap-2">
                    {message.followUpQuestions.map((question) => (
                      <button
                        key={question}
                        type="button"
                        onClick={() => ask(question)}
                        className="rounded-full border border-[#d7b98d] px-3 py-1 text-xs text-[#82501c]"
                      >
                        {question}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            ))}
            {loading && (
              <p className="mr-auto max-w-[85%] rounded-xl bg-[#faf5ec] p-3 text-sm text-[#796b5d]">
                {t("chat.thinking") || "Thinking…"}
              </p>
            )}
          </div>

          {error && (
            <div className="mt-3 flex items-center gap-3 rounded-xl bg-[#fdf0e6] p-3 text-sm text-[#8a4a1a]">
              <span className="min-w-0 flex-1">
                Couldn&apos;t reach the assistant. {error.message}
              </span>
              <button
                type="button"
                onClick={() => retry()}
                disabled={loading}
                className="shrink-0 rounded-full border border-[#d7b98d] px-3 py-1 text-xs font-semibold"
              >
                Retry
              </button>
            </div>
          )}

          <form
            className="mt-3 flex items-end gap-2"
            onSubmit={(event) => {
              event.preventDefault();
              ask(draft);
            }}
          >
            <input
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              placeholder="Ask about this itinerary…"
              maxLength={800}
              className="min-w-0 flex-1 rounded-xl border border-[#dac5a6] bg-white px-4 py-3 text-sm"
            />
            <button
              type="submit"
              disabled={loading || !draft.trim()}
              className="shrink-0 rounded-full bg-[#a6621d] px-5 py-3 text-sm font-semibold text-white disabled:opacity-40"
            >
              Send
            </button>
          </form>
        </>
      )}
    </section>
  );
}

"use client";

import React, { useState, useEffect, useRef } from "react";
import ReactMarkdown from "react-markdown";
import { api, ChatMessage, ApiError } from "@/lib/api";

export function ChatView() {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [inputText, setInputText] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [isInitialLoading, setIsInitialLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const messagesEndRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  const scrollToBottom = () => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  };

  useEffect(() => {
    let cancelled = false;
    const fetchHistory = async () => {
      try {
        const history = await api.getChatHistory();
        if (!cancelled) {
          setMessages(history);
          setIsInitialLoading(false);
        }
      } catch (err) {
        if (!cancelled) {
          setIsInitialLoading(false);
          if (err instanceof ApiError) {
            setError(err.detail);
          }
        }
      }
    };

    fetchHistory();
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    scrollToBottom();
  }, [messages, isLoading]);

  const handleSendMessage = async () => {
    const text = inputText.trim();
    if (!text || isLoading) return;

    setError(null);
    setInputText("");
    const userMsg: ChatMessage = {
      role: "user",
      content: text,
      at: new Date().toISOString(),
    };

    setMessages((prev) => [...prev, userMsg]);
    setIsLoading(true);

    try {
      const res = await api.sendChatMessage(text);
      const assistantMsg: ChatMessage = {
        role: "assistant",
        content: res.reply,
        at: new Date().toISOString(),
      };
      setMessages((prev) => [...prev, assistantMsg]);
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.detail);
      } else {
        setError("Failed to get response from advisor.");
      }
    } finally {
      setIsLoading(false);
      // Refocus textarea
      setTimeout(() => textareaRef.current?.focus(), 50);
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleSendMessage();
    }
  };

  return (
    <div className="tab-fade flex flex-col h-[calc(100vh-14rem)] min-h-[460px]">
      {/* Header Info */}
      <div className="flex items-center justify-between pb-3 mb-4 border-b border-border-subtle shrink-0">
        <span className="font-mono text-xs uppercase tracking-wider text-ink-secondary">
          Advisor Dialogue
        </span>
        <span className="font-mono text-xs text-ink-secondary">
          grounded in your evidence & gaps
        </span>
      </div>

      {/* Message List */}
      <div className="flex-1 overflow-y-auto space-y-5 pr-1 pb-4">
        {isInitialLoading ? (
          <p className="font-mono text-xs text-ink-secondary py-8 text-center">
            Loading dialogue history...
          </p>
        ) : messages.length === 0 ? (
          <div className="text-center py-16 space-y-2">
            <p className="font-serif text-lg text-ink">
              Ask your advisor anything
            </p>
            <p className="text-xs text-ink-secondary max-w-sm mx-auto">
              Discuss project scope, trade-offs, how to adjust your weekly schedule, or how to tackle verification checks.
            </p>
          </div>
        ) : (
          messages.map((msg, idx) => {
            const isUser = msg.role === "user";
            return (
              <div
                key={idx}
                className={`flex flex-col ${isUser ? "items-end" : "items-start"}`}
              >
                <div
                  className={`max-w-[88%] sm:max-w-[85%] rounded-lg p-3 text-sm break-words min-w-0 ${
                    isUser
                      ? "bg-canvas-card border border-border-subtle text-ink"
                      : "text-ink prose-minimal pl-0 pr-2"
                  }`}
                >
                  {isUser ? (
                    <p className="whitespace-pre-wrap">{msg.content}</p>
                  ) : (
                    <ReactMarkdown>{msg.content}</ReactMarkdown>
                  )}
                </div>
                <span className="font-mono text-[10px] text-ink-secondary mt-1 px-1">
                  {msg.at ? msg.at.slice(11, 16) : ""}
                </span>
              </div>
            );
          })
        )}

        {isLoading && (
          <div className="flex flex-col items-start space-y-1">
            <div className="border border-border-subtle rounded-lg px-3 py-2 bg-canvas-card text-xs font-mono text-ink-secondary">
              thinking...
            </div>
          </div>
        )}

        {error && (
          <div className="p-3 rounded bg-[#FDEBEC] dark:bg-[rgba(159,47,45,0.22)] border border-[#FACFD2] dark:border-[rgba(159,47,45,0.35)] text-xs text-[#9F2F2D] dark:text-[#FFA8A8]">
            {error}
          </div>
        )}

        <div ref={messagesEndRef} />
      </div>

      {/* Input area at bottom */}
      <div className="pt-3 border-t border-border-subtle shrink-0">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            handleSendMessage();
          }}
          className="flex items-center gap-2"
        >
          <label htmlFor="chat-input" className="sr-only">
            Message your advisor
          </label>
          <textarea
            id="chat-input"
            ref={textareaRef}
            rows={2}
            value={inputText}
            onChange={(e) => setInputText(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder={isLoading ? "Advisor is thinking..." : "Ask your advisor... (Press Enter to send)"}
            disabled={isLoading}
            className="flex-1 rounded border border-border-subtle bg-canvas-card px-3 py-2 text-sm text-ink placeholder:text-ink-secondary/50 focus:outline-none focus:border-ink transition-colors resize-none disabled:opacity-50"
          />
          <button
            type="submit"
            disabled={isLoading || !inputText.trim()}
            className="h-10 px-4 rounded bg-ink text-canvas hover:opacity-90 disabled:opacity-40 transition-opacity text-xs font-medium shrink-0 cursor-pointer"
          >
            Send
          </button>
        </form>
      </div>
    </div>
  );
}

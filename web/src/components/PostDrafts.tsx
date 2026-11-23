"use client";

import React, { useState, useEffect, useCallback } from "react";
import { api, PostDraft, ApiError } from "@/lib/api";
import { Tag } from "./Tag";

export function PostDrafts() {
  const [posts, setPosts] = useState<PostDraft[]>([]);
  const [loading, setLoading] = useState(true);
  const [hidden, setHidden] = useState(false);
  const [draftTexts, setDraftTexts] = useState<Record<number, string>>({});
  const [savingId, setSavingId] = useState<number | null>(null);
  const [savedId, setSavedId] = useState<number | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [copiedId, setCopiedId] = useState<number | null>(null);

  const loadPosts = useCallback(async () => {
    try {
      setLoading(true);
      const res = await api.getPosts();
      setPosts(res || []);
      const texts: Record<number, string> = {};
      (res || []).forEach((p) => {
        texts[p.id] = p.draft_md;
      });
      setDraftTexts(texts);
      setHidden(false);
    } catch {
      // If endpoint returns 404 or fails, hide section silently
      setHidden(true);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadPosts();
  }, [loadPosts]);

  const handleSelectHook = (postId: number, hook: string) => {
    const currentDraft = draftTexts[postId] ?? "";
    const lines = currentDraft.split("\n");
    lines[0] = hook;
    const updated = lines.join("\n");
    setDraftTexts((prev) => ({ ...prev, [postId]: updated }));
  };

  const handleSaveDraft = async (postId: number) => {
    setActionError(null);
    setSavingId(postId);
    try {
      const text = draftTexts[postId] ?? "";
      await api.updatePost(postId, { draft_md: text });
      setSavedId(postId);
      setTimeout(() => setSavedId(null), 2000);
    } catch (err) {
      if (err instanceof ApiError) {
        setActionError(err.detail);
      } else {
        setActionError("Failed to save post draft.");
      }
    } finally {
      setSavingId(null);
    }
  };

  const handleStatusChange = async (postId: number, newStatus: "posted" | "discarded") => {
    setActionError(null);
    setSavingId(postId);
    try {
      const updated = await api.updatePost(postId, { status: newStatus });
      setPosts((prev) => prev.map((p) => (p.id === postId ? updated : p)));
    } catch (err) {
      if (err instanceof ApiError) {
        setActionError(err.detail);
      } else {
        setActionError(`Failed to update status to ${newStatus}.`);
      }
    } finally {
      setSavingId(null);
    }
  };

  const handleCopy = (postId: number) => {
    const text = draftTexts[postId] ?? "";
    navigator.clipboard.writeText(text);
    setCopiedId(postId);
    setTimeout(() => setCopiedId(null), 2000);
  };

  if (hidden) {
    return null;
  }

  if (loading) {
    return (
      <div className="py-2">
        <p className="font-mono text-xs text-ink-secondary">
          Loading LinkedIn drafts...
        </p>
      </div>
    );
  }

  if (posts.length === 0) {
    return null;
  }

  return (
    <section className="space-y-4">
      <div className="flex flex-col sm:flex-row sm:items-baseline justify-between gap-1 border-b border-border-subtle pb-2">
        <h2 className="font-serif text-xl font-normal text-ink">
          LinkedIn Drafts
        </h2>
        <span className="font-mono text-xs text-ink-secondary">
          {posts.length} drafts
        </span>
      </div>

      <p className="font-mono text-xs text-ink-secondary">
        Drafts only. Sidequest never posts for you.
      </p>

      {actionError && (
        <div className="p-3 rounded bg-[#FDEBEC] dark:bg-[rgba(159,47,45,0.22)] border border-[#FACFD2] dark:border-[rgba(159,47,45,0.35)] text-xs text-[#9F2F2D] dark:text-[#FFA8A8]">
          {actionError}
        </div>
      )}

      <div className="space-y-6">
        {posts.map((post) => {
          const currentText = draftTexts[post.id] ?? post.draft_md;
          const isSaving = savingId === post.id;
          const isSaved = savedId === post.id;
          const isCopied = copiedId === post.id;

          return (
            <div
              key={post.id}
              className="border border-border-subtle rounded-lg p-4 sm:p-5 bg-canvas-card space-y-4"
            >
              <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-2">
                <div className="space-y-0.5 min-w-0">
                  <span className="font-mono text-[11px] uppercase tracking-wider text-ink-secondary block">
                    Post for Task #{post.task_id}
                  </span>
                  <h3 className="font-serif text-lg font-normal text-ink leading-snug break-words">
                    {post.task_title || `Task #${post.task_id}`}
                  </h3>
                </div>
                <Tag label={post.status} variant={post.status} className="shrink-0 text-[10px]" />
              </div>

              {/* Hook options as selectable chips */}
              {post.hook_options && post.hook_options.length > 0 && (
                <div className="space-y-1.5">
                  <span className="font-mono text-[11px] text-ink-secondary uppercase tracking-wider block">
                    Hook options (click to apply as first line):
                  </span>
                  <div className="space-y-1.5">
                    {post.hook_options.map((hook, idx) => (
                      <button
                        key={idx}
                        type="button"
                        onClick={() => handleSelectHook(post.id, hook)}
                        className="w-full text-left p-2 rounded border border-border-subtle bg-canvas hover:bg-canvas/80 text-xs text-ink-muted transition-colors cursor-pointer block leading-relaxed"
                      >
                        <span className="font-mono text-[10px] text-ink-secondary mr-2">
                          #{idx + 1}
                        </span>
                        {hook}
                      </button>
                    ))}
                  </div>
                </div>
              )}

              {/* Textarea for draft */}
              <div className="space-y-1">
                <label
                  htmlFor={`post-draft-${post.id}`}
                  className="font-mono text-[11px] text-ink-secondary uppercase tracking-wider block"
                >
                  Draft
                </label>
                <textarea
                  id={`post-draft-${post.id}`}
                  aria-label={`LinkedIn post draft for ${post.task_title || post.task_id}`}
                  value={currentText}
                  onChange={(e) =>
                    setDraftTexts((prev) => ({
                      ...prev,
                      [post.id]: e.target.value,
                    }))
                  }
                  rows={8}
                  className="w-full min-w-0 p-3 rounded border border-border-subtle bg-canvas text-xs font-mono text-ink leading-relaxed focus:outline-none focus-visible:ring-1 focus-visible:ring-ink resize-y"
                />
              </div>

              {/* Action buttons */}
              <div className="flex flex-wrap items-center justify-between gap-3 pt-2">
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => handleSaveDraft(post.id)}
                    disabled={isSaving}
                    className="px-3 py-1.5 rounded bg-ink text-canvas hover:opacity-90 disabled:opacity-40 transition-opacity text-xs font-medium cursor-pointer"
                  >
                    {isSaving ? "Saving..." : isSaved ? "Saved" : "Save"}
                  </button>

                  <button
                    type="button"
                    onClick={() => handleCopy(post.id)}
                    className="px-3 py-1.5 rounded border border-border-subtle bg-canvas-card hover:bg-canvas text-ink text-xs font-medium transition-colors cursor-pointer"
                  >
                    {isCopied ? "Copied!" : "Copy"}
                  </button>
                </div>

                <div className="flex items-center gap-3 text-xs">
                  {post.status !== "posted" && (
                    <button
                      type="button"
                      onClick={() => handleStatusChange(post.id, "posted")}
                      disabled={isSaving}
                      className="text-ink-secondary hover:text-ink transition-colors cursor-pointer disabled:opacity-40"
                    >
                      Mark posted
                    </button>
                  )}
                  {post.status !== "discarded" && (
                    <>
                      {post.status !== "posted" && (
                        <span className="text-border-subtle select-none">·</span>
                      )}
                      <button
                        type="button"
                        onClick={() => handleStatusChange(post.id, "discarded")}
                        disabled={isSaving}
                        className="text-ink-secondary hover:text-[#9F2F2D] dark:hover:text-[#FFA8A8] transition-colors cursor-pointer disabled:opacity-40"
                      >
                        Discard
                      </button>
                    </>
                  )}
                </div>
              </div>
            </div>
          );
        })}
      </div>
    </section>
  );
}

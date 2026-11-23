"use client";

import React, { useState, useEffect, useCallback } from "react";
import { api, AppState, ApiError } from "@/lib/api";
import { Header, TabType } from "@/components/Header";
import { Onboarding } from "@/components/Onboarding";
import { NowView } from "@/components/NowView";
import { JobsView } from "@/components/JobsView";
import { ChatView } from "@/components/ChatView";
import { TrackerView } from "@/components/TrackerView";

export default function Home() {
  const [state, setState] = useState<AppState | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<TabType>("now");

  const loadState = useCallback(async () => {
    try {
      const data = await api.getState();
      setState(data);
      setError(null);
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.detail);
      } else {
        setError("Unable to connect to the Sidequest backend service.");
      }
    } finally {
      setLoading(false);
    }
  }, []);

  // Initial load
  useEffect(() => {
    loadState();
  }, [loadState]);

  // Polling: Poll /api/state every 5s ONLY while pipeline.running
  useEffect(() => {
    if (!state?.pipeline?.running) return;

    const interval = setInterval(() => {
      loadState();
    }, 5000);

    return () => clearInterval(interval);
  }, [state?.pipeline?.running, loadState]);

  if (loading) {
    return (
      <main className="min-h-screen max-w-2xl mx-auto px-4 py-16 flex items-center justify-center">
        <p className="font-mono text-xs text-ink-secondary tracking-widest uppercase">
          Loading Sidequest...
        </p>
      </main>
    );
  }

  if (error && !state) {
    return (
      <main className="min-h-screen max-w-2xl mx-auto px-4 py-16 space-y-4">
        <h1 className="font-serif text-2xl text-ink">Sidequest</h1>
        <div className="p-4 rounded border border-[#FACFD2] dark:border-[rgba(159,47,45,0.35)] bg-[#FDEBEC] dark:bg-[rgba(159,47,45,0.22)] text-xs text-[#9F2F2D] dark:text-[#FFA8A8] space-y-2">
          <p className="font-medium">Connection Error</p>
          <p>{error}</p>
        </div>
        <button
          type="button"
          onClick={() => {
            setLoading(true);
            loadState();
          }}
          className="px-4 py-2 rounded bg-ink text-canvas hover:opacity-90 text-xs font-medium cursor-pointer"
        >
          Retry connection
        </button>
      </main>
    );
  }

  // If not onboarded, show Onboarding flow
  if (!state?.onboarded) {
    return (
      <main className="min-h-screen max-w-2xl mx-auto px-4 py-8">
        <header className="border-b border-border-subtle py-4 mb-6">
          <h1 className="font-serif text-2xl font-normal tracking-tight text-ink">
            Sidequest
          </h1>
        </header>
        <Onboarding onCompleted={loadState} />
      </main>
    );
  }

  return (
    <main className="min-h-screen max-w-2xl mx-auto px-4 py-8">
      {/* Header with Serif title & tabs: Now · Jobs · Chat · Tracker */}
      <Header
        currentTab={activeTab}
        onSelectTab={setActiveTab}
        isRunning={state.pipeline?.running}
      />

      {/* Main Content Area */}
      <div>
        {activeTab === "now" && (
          <NowView
            dailyNote={state.daily_note}
            activeTask={state.active_task}
            pipeline={state.pipeline}
            onRefresh={loadState}
          />
        )}

        {activeTab === "jobs" && <JobsView />}

        {activeTab === "chat" && <ChatView />}

        {activeTab === "tracker" && (
          <TrackerView
            tasks={state.tasks || []}
            gaps={state.gaps || []}
            skills={state.skills || []}
            postings={state.postings || 0}
            runs={state.runs || []}
            isRunning={state.pipeline?.running || false}
            onRefresh={loadState}
          />
        )}
      </div>
    </main>
  );
}

import React from "react";

export type TabType = "now" | "jobs" | "chat" | "tracker";

interface HeaderProps {
  currentTab: TabType;
  onSelectTab: (tab: TabType) => void;
  isRunning?: boolean;
}

export function Header({ currentTab, onSelectTab, isRunning }: HeaderProps) {
  const tabs: { key: TabType; label: string }[] = [
    { key: "now", label: "Now" },
    { key: "jobs", label: "Jobs" },
    { key: "chat", label: "Chat" },
    { key: "tracker", label: "Tracker" },
  ];

  return (
    <header className="border-b border-border-subtle py-4 mb-8">
      <div className="flex flex-col sm:flex-row sm:items-baseline justify-between gap-3">
        <div className="flex items-baseline gap-2">
          <h1 className="font-serif text-2xl font-normal tracking-tight text-ink">
            Sidequest
          </h1>
          {isRunning && (
            <span
              className="text-[11px] font-mono text-ink-secondary tracking-wide ml-2"
              title="Agent pipeline running"
            >
              [running]
            </span>
          )}
        </div>

        <nav
          className="flex items-center gap-2.5 sm:gap-5 text-xs sm:text-sm flex-wrap"
          aria-label="Main tabs"
          role="tablist"
        >
          {tabs.map((tab, idx) => {
            const isActive = currentTab === tab.key;
            return (
              <React.Fragment key={tab.key}>
                {idx > 0 && (
                  <span className="text-ink-secondary opacity-40 select-none">
                    ·
                  </span>
                )}
                <button
                  type="button"
                  role="tab"
                  aria-selected={isActive}
                  onClick={() => onSelectTab(tab.key)}
                  className={`relative py-1 transition-colors focus:outline-none focus-visible:ring-1 focus-visible:ring-ink cursor-pointer ${
                    isActive
                      ? "text-ink font-medium border-b-2 border-ink"
                      : "text-ink-secondary hover:text-ink"
                  }`}
                >
                  {tab.label}
                </button>
              </React.Fragment>
            );
          })}
        </nav>
      </div>
    </header>
  );
}

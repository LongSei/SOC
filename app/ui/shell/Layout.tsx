import React from "react";

interface LayoutProps {
  children: React.ReactNode;
}

export const Layout: React.FC<LayoutProps> = ({ children }) => {
  return (
    <div className="min-h-screen bg-page text-ink flex flex-col font-sans">
      <main className="flex-1 max-w-[1400px] w-full mx-auto p-4 md:p-6">
        {children}
      </main>
      <footer className="border-t border-line bg-surface py-3 px-6 text-center text-xs text-muted">
        SOC Copilot — Nhóm 6 UET • Non-generative ML + LLM Playbook Triage • Single Writer Application State
      </footer>
    </div>
  );
};

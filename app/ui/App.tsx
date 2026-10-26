import React, { useState, useEffect } from "react";
import { Layout } from "./shell/Layout";
import { Header } from "./shell/Header";
import { StatCards } from "./shell/StatCards";
import { AlertTable } from "./alerts/AlertTable";
import { FlowDetailsModal } from "./alerts/FlowDetailsModal";
import { ActionDialog } from "./actions/ActionDialog";
import { IncidentBrief } from "./brief/IncidentBrief";
import {
  fetchAlerts,
  fetchHealth,
  fetchAlertBrief,
  submitAnalystAction,
  sendSimulatedEvent,
} from "./api";
import type { Alert, BriefResult, SystemHealth } from "./types";

export function App() {
  const [alerts, setAlerts] = useState<Alert[]>([]);
  const [health, setHealth] = useState<SystemHealth | null>(null);
  const [selectedFlowAlert, setSelectedFlowAlert] = useState<Alert | null>(null);

  // Action Dialog State
  const [actionAlert, setActionAlert] = useState<Alert | null>(null);
  const [actionType, setActionType] = useState<
    "acknowledge" | "escalate" | "false_positive" | "close" | null
  >(null);

  // Brief Modal State
  const [briefAlert, setBriefAlert] = useState<Alert | null>(null);
  const [briefData, setBriefData] = useState<BriefResult | null>(null);
  const [isLoadingBrief, setIsLoadingBrief] = useState(false);

  const [isSimulating, setIsSimulating] = useState(false);

  const loadData = async () => {
    try {
      const [alertsData, healthData] = await Promise.all([
        fetchAlerts({ limit: 200 }),
        fetchHealth().catch(() => null),
      ]);
      setAlerts(alertsData);
      if (healthData) setHealth(healthData);
    } catch (err) {
      console.error("Error loading dashboard data:", err);
    }
  };

  useEffect(() => {
    loadData();
    const timer = setInterval(loadData, 5000);
    return () => clearInterval(timer);
  }, []);

  const handleSimulate = async () => {
    setIsSimulating(true);
    try {
      await sendSimulatedEvent();
      await loadData();
    } catch (err) {
      alert("Lỗi khi gửi sự kiện mô phỏng!");
    } finally {
      setIsSimulating(false);
    }
  };

  const handleOpenAction = (
    alert: Alert,
    type: "acknowledge" | "escalate" | "false_positive" | "close"
  ) => {
    setActionAlert(alert);
    setActionType(type);
  };

  const handleActionSubmit = async (
    alertId: string,
    action: "acknowledge" | "escalate" | "false_positive" | "close",
    reason: string
  ) => {
    await submitAnalystAction(alertId, action, reason);
    await loadData();
  };

  const handleOpenBrief = async (alert: Alert) => {
    setBriefAlert(alert);
    setIsLoadingBrief(true);
    try {
      const data = await fetchAlertBrief(alert.alert_id);
      setBriefData(data);
    } catch (err) {
      console.error(err);
      setBriefData(null);
    } finally {
      setIsLoadingBrief(false);
    }
  };

  return (
    <div className="min-h-screen bg-page text-ink font-sans">
      <Header
        health={health}
        onRefresh={loadData}
        onSimulate={handleSimulate}
        isSimulating={isSimulating}
      />

      <Layout>
        <StatCards alerts={alerts} />
        <AlertTable
          alerts={alerts}
          onViewFlow={(alert) => setSelectedFlowAlert(alert)}
          onViewBrief={handleOpenBrief}
          onAction={handleOpenAction}
        />
      </Layout>

      {/* Modals & Drawers */}
      <FlowDetailsModal
        alert={selectedFlowAlert}
        onClose={() => setSelectedFlowAlert(null)}
      />

      <ActionDialog
        alert={actionAlert}
        actionType={actionType}
        onClose={() => {
          setActionAlert(null);
          setActionType(null);
        }}
        onSubmit={handleActionSubmit}
      />

      <IncidentBrief
        brief={briefData}
        isLoading={isLoadingBrief}
        onClose={() => {
          setBriefAlert(null);
          setBriefData(null);
        }}
      />
    </div>
  );
}
export default App;

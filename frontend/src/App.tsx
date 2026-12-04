import { Component, type ErrorInfo, type ReactNode, Suspense, lazy } from "react";
import { Route, Routes } from "react-router-dom";
import Layout from "./components/Layout";
import { EmptyState, LoadingBlock, ToastProvider } from "./components/ui";
import { useDocumentTitle } from "./lib/hooks";

const DashboardPage = lazy(() => import("./pages/Dashboard"));
const InboxPage = lazy(() => import("./pages/Inbox"));
const PropertiesPage = lazy(() => import("./pages/Properties"));
const RequirementsPage = lazy(() => import("./pages/Requirements"));
const MatchesPage = lazy(() => import("./pages/Matches"));
const TasksPage = lazy(() => import("./pages/Tasks"));
const QualityPage = lazy(() => import("./pages/Quality"));
const AskPage = lazy(() => import("./pages/Ask"));
const SimulatorPage = lazy(() => import("./pages/Simulator"));
const SettingsPage = lazy(() => import("./pages/Settings"));
const ImportsPage = lazy(() => import("./pages/Imports"));

class ErrorBoundary extends Component<{ children: ReactNode }, { error: Error | null }> {
  state = { error: null as Error | null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("UI error", error, info);
  }

  render() {
    if (this.state.error) {
      return (
        <div className="page">
          <EmptyState
            title="Something went wrong on this screen"
            description={this.state.error.message}
            action={
              <button className="btn btn-outline" onClick={() => this.setState({ error: null })}>
                Try again
              </button>
            }
          />
        </div>
      );
    }
    return this.props.children;
  }
}

export default function App() {
  useDocumentTitle("MPK Property Desk");
  return (
    <ToastProvider>
      <ErrorBoundary>
        <Layout>
          <Suspense fallback={<div className="page"><LoadingBlock label="Opening workspace…" /></div>}>
            <Routes>
              <Route path="/" element={<DashboardPage />} />
              <Route path="/inbox" element={<InboxPage />} />
              <Route path="/inbox/:conversationId" element={<InboxPage />} />
              <Route path="/properties" element={<PropertiesPage />} />
              <Route path="/requirements" element={<RequirementsPage />} />
              <Route path="/matches" element={<MatchesPage />} />
              <Route path="/tasks" element={<TasksPage />} />
              <Route path="/quality" element={<QualityPage />} />
              <Route path="/ask" element={<AskPage />} />
              <Route path="/simulator" element={<SimulatorPage />} />
              <Route path="/imports" element={<ImportsPage />} />
              <Route path="/settings" element={<SettingsPage />} />
              <Route
                path="*"
                element={
                  <div className="page">
                    <EmptyState title="Page not found" description="This screen does not exist. Use the sidebar to get back." />
                  </div>
                }
              />
            </Routes>
          </Suspense>
        </Layout>
      </ErrorBoundary>
    </ToastProvider>
  );
}

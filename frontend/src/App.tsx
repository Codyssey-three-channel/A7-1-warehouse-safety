// 참고한 원본 (표: docs/code_origins.md)
// - giyeop frontend/src/App.tsx (커밋 12d669b): 이 파일의 바탕. 바뀐 줄은 A7-1-integrated의 git blame으로 본다.
import type { ReactNode } from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { getToken } from './lib/api';
import { RuntimeProvider } from './lib/runtime';
import Layout from './components/Layout';
import LoginPage from './pages/LoginPage';
import DashboardPage from './pages/DashboardPage';
import ExtinguishersPage from './pages/ExtinguishersPage';
import { ZoneCreatePage } from './pages/ZoneEditors';
import { CalibrationPage, RegisterObjectPage, SectorDetailPage } from './pages/SectorPages';
import { AlertDetailPage, AlertListPage } from './pages/AlertPages';
import { AssistantPage, ReportsPage, TrainingPage } from './pages/ReportsTrainingLlm';
import { AdminPage, ApprovalAdminPage, ApprovalsPage } from './pages/ApprovalAdminPages';

function Protected({ children }: { children: ReactNode }) {
  if (!getToken()) return <Navigate to="/login" replace />;
  return <>{children}</>;
}

export default function App() {
  return (
    <RuntimeProvider>
      <BrowserRouter>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route
            path="/"
            element={
              <Protected>
                <Layout />
              </Protected>
            }
          >
            <Route index element={<DashboardPage />} />
            <Route path="extinguishers" element={<ExtinguishersPage />} />
            <Route path="sectors/:zoneId" element={<SectorDetailPage />} />
            <Route path="cameras/:cameraId/calibration" element={<CalibrationPage />} />
            <Route path="zones/:zoneId/register" element={<RegisterObjectPage />} />
            <Route path="zones/new" element={<ZoneCreatePage />} />
            <Route path="alerts" element={<AlertListPage />} />
            <Route path="alerts/:eventId" element={<AlertDetailPage />} />
            <Route path="reports" element={<ReportsPage />} />
            <Route path="training" element={<TrainingPage />} />
            <Route path="assistant" element={<AssistantPage />} />
            <Route path="approvals" element={<ApprovalsPage />} />
            <Route path="approvals/admin" element={<ApprovalAdminPage />} />
            <Route path="admin" element={<AdminPage />} />
          </Route>
        </Routes>
      </BrowserRouter>
    </RuntimeProvider>
  );
}

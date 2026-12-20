import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter, Navigate, Outlet, Route, Routes, useLocation } from 'react-router';
import { AuthProvider, useAuth } from '@/auth';
import { Layout } from '@/components/Layout';
import { AccountPage } from '@/pages/Account';
import { ApprovalsPage } from '@/pages/Approvals';
import { BrokerDetailPage } from '@/pages/BrokerDetail';
import { BrokeragePage } from '@/pages/Brokerage';
import { WithdrawalsPage } from '@/pages/Withdrawals';
import { BrokersPage } from '@/pages/Brokers';
import { EnquiriesPage } from '@/pages/Enquiries';
import { LoginPage } from '@/pages/Login';
import { OverviewPage } from '@/pages/Overview';
import { ProjectsPage } from '@/pages/Projects';
import { SettingsPage } from '@/pages/Settings';
import './styles.css';

function Protected() {
  const { user } = useAuth();
  const location = useLocation();
  if (!user) return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />;
  return <Layout />;
}

/** Settings are for admins; brokerage and withdrawals for HODs too. The rest is everyone's, limited to their projects (by the backend). */
function Only({ heads = false }: { heads?: boolean }) {
  const role = useAuth().user?.role ?? 'admin';
  return role === 'admin' || (heads && role === 'head') ? <Outlet /> : <Navigate to="/" replace />;
}

function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route element={<Protected />}>
        <Route path="approvals" element={<ApprovalsPage />} />
        <Route path="account" element={<AccountPage />} />
        <Route index element={<OverviewPage />} />
        <Route path="brokers" element={<BrokersPage />} />
        <Route path="brokers/:id" element={<BrokerDetailPage />} />
        <Route path="enquiries" element={<EnquiriesPage />} />
        <Route path="projects" element={<ProjectsPage />} />
        <Route element={<Only heads />}>
          <Route path="brokerage" element={<BrokeragePage />} />
          <Route path="withdrawals" element={<WithdrawalsPage />} />
        </Route>
        <Route element={<Only />}>
          <Route path="settings/:section?" element={<SettingsPage />} />
        </Route>
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}

/** VITE_ENV_LABEL (e.g. TEST): a strip on every page, so nobody mistakes the test portal for the real one. */
function EnvBanner() {
  const label = import.meta.env.VITE_ENV_LABEL;
  if (!label) return null;
  return (
    <div className="env-banner" role="note">
      {label} portal: test data and the Salesforce sandbox, not the real one
    </div>
  );
}

if (import.meta.env.VITE_ENV_LABEL) document.title = `[${import.meta.env.VITE_ENV_LABEL}] ${document.title}`;

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <BrowserRouter basename={import.meta.env.BASE_URL.replace(/\/+$/, '')}>
      <EnvBanner />
      <AuthProvider>
        <App />
      </AuthProvider>
    </BrowserRouter>
  </StrictMode>,
);

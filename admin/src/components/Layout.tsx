import { useState } from 'react';
import { NavLink, Outlet, useLocation } from 'react-router';
import { brokerApi, withdrawalApi } from '@/api/services';
import { useAuth } from '@/auth';
import { useAsync } from '@/hooks/useAsync';
import { Icon, type IconName } from './icons';

function initials(name?: string) {
  const parts = (name ?? '').trim().split(/\s+/).filter(Boolean);
  return ((parts[0]?.[0] ?? '') + (parts.length > 1 ? (parts[parts.length - 1]?.[0] ?? '') : '')).toUpperCase() || '?';
}

// Remembered per browser; the menu works the same without it.
const COLLAPSED_KEY = 'admin_sidebar_collapsed';

function readCollapsed() {
  try {
    return localStorage.getItem(COLLAPSED_KEY) === '1';
  } catch {
    return false;
  }
}

const ROLE_LABELS = { admin: 'Administrator', head: 'HOD', sales_manager: 'Sales manager' } as const;
const PORTAL_LABELS = { admin: 'Partner admin', head: 'HOD portal', sales_manager: 'Sales manager portal' } as const;

function Item({ to, icon, label, end, badge }: { to: string; icon: IconName; label: string; end?: boolean; badge?: number }) {
  return (
    // The title names the page while only icons show.
    <NavLink to={to} end={end} title={label}>
      <Icon name={icon} />
      <span>{label}</span>
      {badge ? (
        <span className="count" aria-label={`${badge} pending`}>
          {badge}
        </span>
      ) : null}
    </NavLink>
  );
}

export function Layout() {
  const { user, signOut } = useAuth();
  const role = user?.role ?? 'admin';
  const salesManager = role === 'sales_manager';
  const { pathname } = useLocation();
  // Refetched on navigation so the badge drops after approvals. Sales managers don't decide registrations.
  const pending = useAsync(() => (salesManager ? Promise.resolve([]) : brokerApi.list({ status: 'Pending Approval' })), pathname);
  const pendingCount = pending.data?.length ?? 0;
  // Withdrawal requests not decided yet (admins and HODs handle them).
  const waiting = useAsync(() => (salesManager ? Promise.resolve(undefined) : withdrawalApi.list('requested')), pathname);
  const waitingCount = waiting.data?.waiting ?? 0;
  const [collapsed, setCollapsed] = useState(readCollapsed);
  const toggle = () => {
    setCollapsed((c) => {
      try {
        localStorage.setItem(COLLAPSED_KEY, c ? '0' : '1');
      } catch {
        // Private window: it just isn't remembered.
      }
      return !c;
    });
  };

  return (
    <div className={`shell${collapsed ? ' collapsed' : ''}`}>
      <aside className="sidebar">
        <div className="sidebar-brand">
          <img className="logo-full" src={`${import.meta.env.BASE_URL}logo.png`} alt="Ambuja Neotia" />
          <img className="logo-mark" src={`${import.meta.env.BASE_URL}favicon.png`} alt="Ambuja Neotia" />
          <span>{PORTAL_LABELS[role]}</span>
        </div>
        <button
          type="button"
          className="sidebar-toggle"
          onClick={toggle}
          aria-expanded={!collapsed}
          aria-label={collapsed ? 'Expand menu' : 'Collapse menu'}
          title={collapsed ? 'Expand menu' : 'Collapse menu'}
        >
          <Icon name={collapsed ? 'chevronRight' : 'chevronLeft'} size={16} />
        </button>
        <nav className="nav" aria-label="Main">
          <div className="nav-group">Workspace</div>
          <Item to="/" end icon="overview" label="Overview" />
          <Item to="/approvals" icon="approvals" label="Approvals" badge={pendingCount} />
          <Item to="/enquiries" icon="leads" label="Leads" />
          <Item to="/brokers" icon="brokers" label="Brokers" />
          <Item to="/projects" icon="projects" label="Projects" />
          {salesManager ? null : (
            <>
              <Item to="/brokerage" icon="rupee" label="Brokerage" />
              <Item to="/withdrawals" icon="wallet" label="Withdrawals" badge={waitingCount} />
            </>
          )}
          <div className="nav-group">Account</div>
          {role === 'admin' ? <Item to="/settings" icon="settings" label="Settings" /> : null}
          <Item to="/account" icon="key" label="Change password" />
        </nav>
        <div className="sidebar-user">
          <div className="avatar" aria-hidden>
            {initials(user?.name)}
          </div>
          <div className="who">
            <div className="name">{user?.name}</div>
            <div className="role">{ROLE_LABELS[role]}</div>
          </div>
          <button type="button" onClick={signOut} title="Log out" aria-label="Log out">
            <Icon name="logout" />
          </button>
        </div>
      </aside>
      <main className="main">
        <Outlet />
      </main>
    </div>
  );
}

import { NavLink, Outlet, useLocation } from 'react-router';
import { brokerApi } from '@/api/services';
import { useAuth } from '@/auth';
import { useAsync } from '@/hooks/useAsync';
import { Icon, type IconName } from './icons';

function initials(name?: string) {
  const parts = (name ?? '').trim().split(/\s+/).filter(Boolean);
  return ((parts[0]?.[0] ?? '') + (parts.length > 1 ? (parts[parts.length - 1]?.[0] ?? '') : '')).toUpperCase() || '?';
}

function Item({ to, icon, label, end, badge }: { to: string; icon: IconName; label: string; end?: boolean; badge?: number }) {
  return (
    <NavLink to={to} end={end}>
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
  const manager = user?.role === 'sales_manager';
  const { pathname } = useLocation();
  // Refetched on navigation so the badge drops after approvals.
  const pending = useAsync(() => brokerApi.list({ status: 'Pending Approval' }), pathname);
  const pendingCount = pending.data?.length ?? 0;

  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="sidebar-brand">
          <img src="/logo.png" alt="Ambuja Neotia" />
          <span>{manager ? 'Sales manager portal' : 'Partner admin'}</span>
        </div>
        <nav className="nav" aria-label="Main">
          <div className="nav-group">Workspace</div>
          <Item to="/" end icon="overview" label="Overview" />
          <Item to="/approvals" icon="approvals" label="Approvals" badge={pendingCount} />
          <Item to="/enquiries" icon="leads" label="Leads" />
          <Item to="/brokers" icon="brokers" label="Brokers" />
          <Item to="/projects" icon="projects" label="Projects" />
          <div className="nav-group">Account</div>
          {manager ? null : <Item to="/settings" icon="settings" label="Settings" />}
          <Item to="/account" icon="key" label="Change password" />
        </nav>
        <div className="sidebar-user">
          <div className="avatar" aria-hidden>
            {initials(user?.name)}
          </div>
          <div className="who">
            <div className="name">{user?.name}</div>
            <div className="role">{manager ? 'Sales manager' : 'Administrator'}</div>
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

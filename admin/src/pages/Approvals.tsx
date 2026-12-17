import { useState, type ReactNode } from 'react';
import { useSearchParams } from 'react-router';
import { brokerApi, projectApi } from '@/api/services';
import { useAuth } from '@/auth';
import { AccountDetails } from '@/components/AccountDetails';
import { BrokerProjects, NO_PROJECTS } from '@/components/BrokerProjects';
import { ExpandRow } from '@/components/ExpandRow';
import { Card, EmptyState, ErrorState, Loading, PageHeader } from '@/components/ui';
import { useAsync } from '@/hooks/useAsync';
import type { BrokerWithStats, ProjectRef } from '@/types';
import { formatDate } from '@/utils/format';
import { LeadRequestsCard } from './LeadRequestsCard';

type Outcome = 'approved' | 'approved-not-synced' | 'rejected' | 'synced' | 'rera';

const NOTICES: Record<Outcome, (name: string) => string> = {
  approved: (n) => `${n} approved and created in Salesforce. They've been notified and can now log in.`,
  'approved-not-synced': (n) => `${n} approved, but Salesforce didn't accept the account yet. See why and retry under “Approved, not yet in Salesforce”.`,
  rejected: (n) => `${n} rejected. Nothing was sent to Salesforce.`,
  synced: (n) => `${n} is now in Salesforce. They've been notified and can now log in.`,
  rera: (n) => `${n}'s RERA number is recorded, and they can submit leads. Please add the number to their account in Salesforce too.`,
};

const byOldest = (a: BrokerWithStats, b: BrokerWithStats) => (a.createdDate ?? '').localeCompare(b.createdDate ?? '');

/** Everything waiting for a decision: leads, and for HODs and admins also registrations. The first decision counts. */
export function ApprovalsPage() {
  const { user } = useAuth();
  if (user?.role === 'sales_manager') {
    return (
      <>
        <PageHeader title="Approvals" subtitle="New leads for your projects. You, the project’s HOD or an admin can approve; the first decision counts." />
        <LeadRequestsCard page onDecided={() => undefined} />
      </>
    );
  }
  return <AllApprovals />;
}

type Tab = 'registrations' | 'leads' | 'salesforce' | 'rera';

/** A tab per queue (?tab=). All stay mounted, so a half-written reason survives a look at another one. */
function AllApprovals() {
  const [params, setParams] = useSearchParams();
  const lists = useAsync(() =>
    Promise.all([
      brokerApi.list({ status: 'Pending Approval' }),
      brokerApi.listReraPending(),
      // Approved, but Salesforce refused the account: to retry.
      brokerApi.list({ status: 'Approved' }),
    ]),
  );
  // The projects this user can give a new broker: an HOD's own, every one for admins.
  const projects = useAsync(() => projectApi.list());
  const [leadCount, setLeadCount] = useState<number>();
  const [notice, setNotice] = useState<{ text: string; warning: boolean }>();
  const [pending, rera, approved] = lists.data ?? [[], [], []];
  const count = (n: number) => (lists.data ? n : undefined);

  const tabs: { id: Tab; label: string; count?: number }[] = [
    { id: 'registrations', label: 'New registrations', count: count(pending.length) },
    { id: 'leads', label: 'Leads pending approval', count: leadCount },
    { id: 'salesforce', label: 'Approved, not yet in Salesforce', count: count(approved.length) },
    { id: 'rera', label: 'Waiting for RERA approval', count: count(rera.length) },
  ];
  const tab = tabs.find((t) => t.id === params.get('tab'))?.id ?? 'registrations';

  const onDone = (b: BrokerWithStats, outcome: Outcome) => {
    setNotice({ text: NOTICES[outcome](b.accountName), warning: outcome === 'approved-not-synced' });
    lists.reload();
  };

  /** A broker queue: its note, then one row per broker. */
  const queue = (id: Tab, note: string, empty: string, rows: ReactNode[]) => (
    <div hidden={tab !== id}>
      <Card>
        <p className="section-note">{note}</p>
        {lists.error && !lists.data ? (
          <ErrorState message={lists.error} onRetry={lists.reload} />
        ) : !lists.data ? (
          <Loading />
        ) : rows.length ? (
          <ul className="expand-list" style={{ opacity: lists.loading ? 0.6 : 1 }}>
            {rows}
          </ul>
        ) : (
          <EmptyState title={empty} />
        )}
      </Card>
    </div>
  );

  return (
    <>
      <PageHeader title="Approvals" subtitle="An HOD or an admin can approve registrations and leads, and a project’s sales managers its leads. The first decision counts." />
      <nav className="page-tabs" aria-label="Approvals">
        {tabs.map((t) => (
          <button
            key={t.id}
            type="button"
            className={t.id === tab ? 'active' : undefined}
            aria-current={t.id === tab ? 'true' : undefined}
            onClick={() => {
              setNotice(undefined);
              setParams(t.id === 'registrations' ? {} : { tab: t.id }, { replace: true });
            }}
          >
            {t.label}
            {t.count != null ? <span className={`tab-count${t.count ? ' some' : ''}`}>{t.count}</span> : null}
          </button>
        ))}
      </nav>
      {notice ? (
        <div className={notice.warning ? 'alert alert-error' : 'alert alert-success'} role="status">
          {notice.text}
        </div>
      ) : null}

      {queue(
        'registrations',
        'Check the numbers against the documents. Approving creates the broker’s account in Salesforce.',
        'No registrations waiting for approval',
        [...pending].sort(byOldest).map((b) => <RegistrationRow key={b.id} broker={b} projects={projects.data} projectsError={projects.error} onDone={(o) => onDone(b, o)} />),
      )}
      <div hidden={tab !== 'leads'}>
        <LeadRequestsCard page onDecided={() => undefined} onCount={setLeadCount} />
      </div>
      {queue(
        'salesforce',
        'Approved, but the account isn’t in Salesforce yet. If Salesforce refused it, open the row to see why, fix the cause, then retry. The broker sees “Approval pending” in the app until then.',
        'Nothing waiting on Salesforce',
        [...approved].sort(byOldest).map((b) => <SetupRow key={b.id} broker={b} onDone={() => onDone(b, 'synced')} />),
      )}
      {queue(
        'rera',
        'These brokers registered with a RERA application number. They can log in, but can’t submit leads until you record their RERA number.',
        'Nobody is waiting for RERA',
        [...rera].sort(byOldest).map((b) => <ReraRow key={b.id} broker={b} onDone={() => onDone(b, 'rera')} />),
      )}
    </>
  );
}

function ActionError({ text }: { text?: string }) {
  return text ? (
    <div className="alert alert-error" role="alert" style={{ margin: 0 }}>
      {text}
    </div>
  ) : null;
}

function RegistrationRow({
  broker: b,
  projects,
  projectsError,
  onDone,
}: {
  broker: BrokerWithStats;
  projects?: ProjectRef[];
  projectsError?: string;
  onDone: (o: Outcome) => void;
}) {
  const isAdmin = (useAuth().user?.role ?? 'admin') === 'admin';
  const [choice, setChoice] = useState(NO_PROJECTS);
  const [open, setOpen] = useState(false);
  const [mode, setMode] = useState<'idle' | 'approve' | 'reject'>('idle');
  const [reason, setReason] = useState('');
  const { busy, error, run } = useAction();
  const start = (m: 'approve' | 'reject') => {
    setMode(m);
    setOpen(true);
  };

  return (
    <ExpandRow
      title={b.accountName}
      date={formatDate(b.createdDate)}
      open={open}
      onToggle={() => setOpen(!open)}
      actions={
        <>
          <button className="btn btn-success btn-small" disabled={busy} onClick={() => start('approve')}>
            Approve
          </button>
          <button className="btn btn-danger btn-small" disabled={busy} onClick={() => start('reject')}>
            Reject
          </button>
        </>
      }
    >
      <ActionError text={error} />
      {mode === 'approve' ? (
        <div className="confirm-box">
          <p>Approve {b.accountName}? This creates their account in Salesforce and lets them log in.</p>
          {projects?.length ? (
            <BrokerProjects projects={projects} value={choice} onChange={setChoice} canGiveAll={isAdmin} />
          ) : (
            <ActionError
              text={
                projects
                  ? 'You have no projects to give this broker. Ask an admin to add you to your projects, or to approve this registration.'
                  : projectsError && `Couldn’t load the projects: ${projectsError}`
              }
            />
          )}
          <div className="approval-actions">
            <button
              className="btn btn-success"
              disabled={busy || !projects?.length || (!choice.all && !choice.projectIds.length)}
              onClick={() =>
                run(
                  () => brokerApi.approve(b.id, choice),
                  (res) => onDone(res.syncError ? 'approved-not-synced' : 'approved'),
                )
              }
            >
              {busy ? 'Approving…' : 'Yes, approve'}
            </button>
            <button className="btn btn-ghost" disabled={busy} onClick={() => setMode('idle')}>
              Cancel
            </button>
          </div>
        </div>
      ) : null}
      {mode === 'reject' ? (
        <div className="confirm-box">
          <label className="field">
            Reason for rejection (shown to the broker in the app)
            <textarea className="input" value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} autoFocus />
          </label>
          <div className="approval-actions">
            <button
              className="btn btn-danger"
              disabled={busy || !reason.trim()}
              onClick={() => run(() => brokerApi.reject(b.id, reason.trim()), () => onDone('rejected'))}
            >
              {busy ? 'Rejecting…' : 'Reject registration'}
            </button>
            <button className="btn btn-ghost" disabled={busy} onClick={() => setMode('idle')}>
              Cancel
            </button>
          </div>
        </div>
      ) : null}
      {b.reraPending ? <p className="danger-text">RERA not approved yet: no leads until the RERA number is recorded.</p> : null}
      <AccountDetails broker={b} />
    </ExpandRow>
  );
}

function ReraRow({ broker: b, onDone }: { broker: BrokerWithStats; onDone: () => void }) {
  const [open, setOpen] = useState(false);
  const [number, setNumber] = useState('');
  const { busy, error, run } = useAction();
  return (
    <ExpandRow
      title={b.accountName}
      date={formatDate(b.createdDate)}
      open={open}
      onToggle={() => setOpen(!open)}
      actions={
        <button className="btn btn-success btn-small" disabled={open} onClick={() => setOpen(true)}>
          Record RERA number
        </button>
      }
    >
      <ActionError text={error} />
      <form
        className="confirm-box"
        onSubmit={(e) => {
          e.preventDefault();
          void run(() => brokerApi.recordRera(b.id, number.trim()), onDone);
        }}
      >
        <p>RERA application {String(b.raw.RERA_Application_No__c ?? '—')}</p>
        <div className="approval-actions">
          <input className="input" placeholder="Approved RERA number" aria-label={`RERA number of ${b.accountName}`} value={number} maxLength={255} onChange={(e) => setNumber(e.target.value)} />
          <button className="btn btn-success" type="submit" disabled={busy || number.trim().length < 3}>
            {busy ? 'Saving…' : 'RERA approved'}
          </button>
        </div>
      </form>
      <AccountDetails broker={b} />
    </ExpandRow>
  );
}

function SetupRow({ broker: b, onDone }: { broker: BrokerWithStats; onDone: () => void }) {
  const [open, setOpen] = useState(false);
  const { busy, error, run } = useAction();
  return (
    <ExpandRow
      title={b.accountName}
      date={formatDate(b.createdDate)}
      open={open}
      onToggle={() => setOpen(!open)}
      actions={
        b.syncError ? (
          <button
            className="btn btn-secondary btn-small"
            disabled={busy}
            onClick={() => {
              setOpen(true); // where Salesforce's answer shows
              void run(() => brokerApi.sync(b.id), onDone);
            }}
          >
            {busy ? 'Retrying…' : 'Retry Salesforce'}
          </button>
        ) : null
      }
    >
      <ActionError text={error ?? (b.syncError ? `Salesforce said: ${b.syncError}` : undefined)} />
      <AccountDetails broker={b} />
    </ExpandRow>
  );
}

/** Runs one approval action with busy/error state; the error stays on the card that failed. */
function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const run = async <T,>(action: () => Promise<T>, onSuccess: (result: T) => void) => {
    setBusy(true);
    setError(undefined);
    try {
      onSuccess(await action());
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  };
  return { busy, error, run };
}

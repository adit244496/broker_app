import { useState } from 'react';
import { brokerApi } from '@/api/services';
import { useAuth } from '@/auth';
import { AccountDetails } from '@/components/AccountDetails';
import { BrokerStatusBadge, Card, EmptyState, ErrorState, Loading, PageHeader } from '@/components/ui';
import { useAsync } from '@/hooks/useAsync';
import type { BrokerWithStats } from '@/types';
import { formatDate } from '@/utils/format';
import { LeadRequestsCard } from './LeadRequestsCard';

type Outcome = 'approved' | 'approved-not-synced' | 'rejected' | 'synced' | 'rera';

const NOTICES: Record<Outcome, (name: string) => string> = {
  approved: (n) => `${n} approved and created in Salesforce. They've been notified and can now log in.`,
  'approved-not-synced': (n) => `${n} approved, but Salesforce didn't accept the account yet. See why and retry below.`,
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
        <LeadRequestsCard onDecided={() => undefined} />
      </>
    );
  }
  return <AllApprovals />;
}

function AllApprovals() {
  const lists = useAsync(() =>
    Promise.all([
      brokerApi.list({ status: 'Pending Approval' }),
      brokerApi.listReraPending(),
      // Approved, but Salesforce refused the account: to retry.
      brokerApi.list({ status: 'Approved' }),
    ]),
  );
  const [notice, setNotice] = useState<{ text: string; warning: boolean }>();
  const [pending, rera, approved] = lists.data ?? [[], [], []];

  const onDone = (b: BrokerWithStats, outcome: Outcome) => {
    setNotice({ text: NOTICES[outcome](b.accountName), warning: outcome === 'approved-not-synced' });
    lists.reload();
  };

  return (
    <>
      <PageHeader title="Approvals" subtitle="New leads and channel partner registrations from the app. An HOD or an admin can approve either, and a project’s sales managers its leads; the first decision counts." />
      {notice ? (
        <div className={notice.warning ? 'alert alert-error' : 'alert alert-success'} role="status">
          {notice.text}
        </div>
      ) : null}

      <LeadRequestsCard onDecided={() => undefined} />

      {lists.error && !lists.data ? (
        <ErrorState message={lists.error} onRetry={lists.reload} />
      ) : !lists.data ? (
        <Loading />
      ) : (
        <div className="stack" style={{ opacity: lists.loading ? 0.6 : 1 }}>
          <h2 className="section-title">New registrations ({pending.length})</h2>
          <p className="section-note">Check the numbers against the documents. Approving creates the broker’s account in Salesforce.</p>
          {pending.length ? (
            [...pending].sort(byOldest).map((b) => <ApprovalCard key={b.id} broker={b} onDone={(o) => onDone(b, o)} />)
          ) : (
            <Card>
              <EmptyState title="All caught up" message="There are no registrations waiting for approval." />
            </Card>
          )}

          <h2 className="section-title">Waiting for RERA approval ({rera.length})</h2>
          <p className="section-note">
            These brokers registered with a RERA application number. They can log in, but can’t submit leads until you record their RERA number.
          </p>
          {rera.length ? (
            rera.map((b) => <ReraCard key={b.id} broker={b} onDone={() => onDone(b, 'rera')} />)
          ) : (
            <Card>
              <EmptyState title="Nobody is waiting for RERA" />
            </Card>
          )}

          <h2 className="section-title">Approved · not yet in Salesforce ({approved.length})</h2>
          <p className="section-note">
            If Salesforce refused an approved account, it waits here with Salesforce’s message: fix the cause, then retry. The broker sees “Approval
            pending” in the app until then.
          </p>
          {approved.length ? (
            [...approved].sort(byOldest).map((b) => <SetupCard key={b.id} broker={b} onDone={() => onDone(b, 'synced')} />)
          ) : (
            <Card>
              <EmptyState title="Nothing waiting on Salesforce" />
            </Card>
          )}
        </div>
      )}
    </>
  );
}

function ReraCard({ broker: b, onDone }: { broker: BrokerWithStats; onDone: () => void }) {
  const [number, setNumber] = useState('');
  const { busy, error, run } = useAction();
  return (
    <section className="card approval" aria-label={b.accountName}>
      <div className="approval-head">
        <div>
          <h2>{b.accountName}</h2>
          <p>RERA application {String(b.raw.RERA_Application_No__c ?? '')} · registered {formatDate(b.createdDate)}</p>
        </div>
        <form
          className="reject-inline"
          onSubmit={(e) => {
            e.preventDefault();
            void run(() => brokerApi.recordRera(b.id, number.trim()), onDone);
          }}
        >
          <input className="input" placeholder="Approved RERA number" aria-label={`RERA number of ${b.accountName}`} value={number} maxLength={255} onChange={(e) => setNumber(e.target.value)} />
          <button className="btn btn-success" type="submit" disabled={busy || number.trim().length < 3}>
            {busy ? 'Saving…' : 'RERA approved'}
          </button>
        </form>
      </div>
      <AccountDetails broker={b} />
      {error ? (
        <div className="alert alert-error" role="alert" style={{ margin: 0 }}>
          {error}
        </div>
      ) : null}
    </section>
  );
}

function ApprovalCard({ broker: b, onDone }: { broker: BrokerWithStats; onDone: (o: Outcome) => void }) {
  const [mode, setMode] = useState<'idle' | 'confirm-approve' | 'reject'>('idle');
  const [reason, setReason] = useState('');
  const { busy, error, run } = useAction();

  return (
    <section className="card approval" aria-label={b.accountName}>
      <div className="approval-head">
        <div>
          <h2>{b.accountName}</h2>
          <p>
            Registered {formatDate(b.createdDate)}
            {b.reraPending ? <span className="danger-text"> · RERA not approved yet: no leads until the RERA number is recorded</span> : null}
          </p>
        </div>
        {mode === 'idle' ? (
          <div className="approval-actions">
            <button className="btn btn-success" onClick={() => setMode('confirm-approve')}>
              Approve
            </button>
            <button className="btn btn-danger" onClick={() => setMode('reject')}>
              Reject
            </button>
          </div>
        ) : null}
      </div>

      <AccountDetails broker={b} />
      {error ? (
        <div className="alert alert-error" role="alert" style={{ margin: 0 }}>
          {error}
        </div>
      ) : null}

      {mode === 'confirm-approve' ? (
        <div className="approval-actions">
          <span style={{ alignSelf: 'center' }}>
            Approve {b.accountName}? This creates their account in Salesforce and lets them log in.
          </span>
          <button
            className="btn btn-success"
            disabled={busy}
            onClick={() =>
              run(
                () => brokerApi.approve(b.id),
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
      ) : null}

      {mode === 'reject' ? (
        <div className="reject-box">
          <label className="field">
            Reason for rejection (shown to the broker in the app)
            <textarea value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} autoFocus />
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
    </section>
  );
}

function SetupCard({ broker: b, onDone }: { broker: BrokerWithStats; onDone: () => void }) {
  const { busy, error, run } = useAction();
  return (
    <section className="card approval" aria-label={b.accountName}>
      <div className="approval-head">
        <div>
          <h2>{b.accountName}</h2>
          <p>
            Registered {formatDate(b.createdDate)}
          </p>
        </div>
        <div className="approval-actions">
          <BrokerStatusBadge status={b.status} />
          {b.syncError ? (
            <button className="btn btn-secondary" disabled={busy} onClick={() => run(() => brokerApi.sync(b.id), onDone)}>
              {busy ? 'Retrying…' : 'Retry Salesforce'}
            </button>
          ) : null}
        </div>
      </div>
      {b.syncError ? (
        <div className="alert alert-error" style={{ margin: 0 }}>
          Salesforce said: {b.syncError}
        </div>
      ) : null}
      <AccountDetails broker={b} />
      {error ? (
        <div className="alert alert-error" role="alert" style={{ margin: 0 }}>
          {error}
        </div>
      ) : null}
    </section>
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

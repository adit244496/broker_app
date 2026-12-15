import { useState } from 'react';
import { Link } from 'react-router';
import { leadRequestApi } from '@/api/services';
import { useAuth } from '@/auth';
import { Card, ErrorState } from '@/components/ui';
import { useAsync } from '@/hooks/useAsync';
import type { LeadRequest, LinkedLead } from '@/types';
import { formatDate, toDateKey } from '@/utils/format';
import { DuplicateGroup, LeadDetails, type Settle } from './DuplicateGroup';

const DUPLICATE_REASON = 'This customer is already registered with Ambuja Neotia.';
const name = (r: LeadRequest) => `${r.firstName ?? ''} ${r.lastName}`.trim();

/**
 * Every lead brokers submitted that nobody has approved or rejected yet (admins and the project's
 * HODs and sales managers, here or from their email). Approving creates it in Salesforce. A customer
 * submitted more than once is one entry, to pick which lead stays. Hidden when nothing is waiting.
 */
export function LeadRequestsCard({ onDecided }: { onDecided: () => void }) {
  const { user } = useAuth();
  const requests = useAsync(() => leadRequestApi.list('Pending'));
  const [busy, setBusy] = useState<string>();
  const [rejecting, setRejecting] = useState<string>();
  const [reason, setReason] = useState('');
  // Site visit dates to suggest instead of the broker's, by request.
  const [visits, setVisits] = useState<Record<string, string>>({});
  const [notice, setNotice] = useState<{ kind: 'success' | 'error'; text: string }>();

  const rows = requests.data ?? [];
  if (requests.error && !requests.data) {
    return (
      <Card title="Leads waiting for approval" className="lead-requests">
        <ErrorState message={requests.error} onRetry={requests.reload} />
      </Card>
    );
  }
  if (!rows.length && !notice) return null;

  // A customer with several leads is decided as one; those come first. The rest one by one, as they came.
  const groups = new Map<string, LeadRequest[]>();
  // By customer key: masked numbers of two different customers can look the same.
  const key = (r: LeadRequest) => r.customerKey ?? r.mobile;
  for (const r of rows) if (r.isDuplicate) groups.set(key(r), [...(groups.get(key(r)) ?? []), r]);
  const singles = rows.filter((r) => !r.isDuplicate);

  /** `action` returns the message to show. */
  const run = async (id: string, action: () => Promise<string>) => {
    setBusy(id);
    setNotice(undefined);
    try {
      const text = await action();
      setNotice({ kind: 'success', text });
      setRejecting(undefined);
      onDecided();
    } catch (e) {
      setNotice({ kind: 'error', text: (e as Error).message });
    } finally {
      setBusy(undefined);
      // Also after an error: Salesforce may just have told us it's a duplicate, or someone else decided.
      requests.reload();
    }
  };
  const newDate = (d?: string) => (d ? ` The broker is told of the new site visit date, ${formatDate(d)}.` : '');
  const rejected = (n: number) => (n ? ` ${n} other${n === 1 ? '' : 's'} waiting for this customer ${n === 1 ? 'was' : 'were'} rejected.` : '');

  const approve = (r: LeadRequest) =>
    void run(r.id, async () => {
      await leadRequestApi.approve(r.id, { acceptDuplicate: false, visitDate: visits[r.id] });
      return `${name(r)}'s lead was approved and sent to Salesforce.${newDate(visits[r.id])}`;
    });

  const settle = (group: LeadRequest[], s: Settle) =>
    void run(group[0]!.id, async () => {
      if (s.kind === 'pick') {
        const n = await leadRequestApi.approve(s.request.id, { acceptDuplicate: true, visitDate: s.visitDate, rejectOthers: s.rejectOthers });
        return `${s.request.brokerName}'s lead for ${name(s.request)} was sent to Salesforce.${newDate(s.visitDate)}${rejected(n)}`;
      }
      const n = await leadRequestApi.reject(group[0]!.id, DUPLICATE_REASON, { leadId: s.lead.id });
      return `${s.lead.broker ?? 'The existing'} lead for ${name(group[0]!)} stays. ${n + 1} waiting ${n ? 'were' : 'was'} rejected.`;
    });

  const reject = (r: LeadRequest) => {
    if (reason.trim().length < 3) {
      setNotice({ kind: 'error', text: 'Please enter a reason (the broker sees it).' });
      return;
    }
    void run(r.id, async () => {
      await leadRequestApi.reject(r.id, reason.trim());
      return `${r.brokerName ?? 'The broker'}'s lead for ${name(r)} was rejected.`;
    });
  };

  const startReject = (r: LeadRequest) => {
    setRejecting(r.id);
    setReason(r.isDuplicate ? DUPLICATE_REASON : '');
  };
  const rejectForm = (r: LeadRequest) => (
    <div className="reject-inline">
      <input
        className="input"
        placeholder="Reason (shown to the broker)"
        aria-label={`Reason for rejecting ${r.brokerName ?? ''}'s lead for ${name(r)}`}
        value={reason}
        maxLength={500}
        autoFocus
        onChange={(e) => setReason(e.target.value)}
      />
      <button className="btn btn-danger" disabled={!!busy} onClick={() => reject(r)}>
        Reject{r.isDuplicate ? ` ${r.brokerName ?? ''}` : ''}
      </button>
      <button className="btn btn-ghost" disabled={!!busy} onClick={() => setRejecting(undefined)}>
        Cancel
      </button>
    </div>
  );

  return (
    <Card
      className="lead-requests"
      title={`Leads waiting for approval${rows.length ? ` (${rows.length})` : ''}`}
      note="New leads only go to Salesforce once an admin, or an HOD or sales manager of the project, approves them."
    >
      {notice ? (
        <div className={`alert alert-${notice.kind}`} role={notice.kind === 'error' ? 'alert' : 'status'}>
          {notice.text}
        </div>
      ) : null}
      {[...groups.values()].map((group) => {
        const inGroup = group.find((r) => r.id === rejecting);
        return (
          <div key={key(group[0]!)}>
            <DuplicateGroup requests={group} manager={(user?.role ?? 'admin') !== 'admin'} busy={!!busy} onSettle={(s) => settle(group, s)} onReject={startReject} />
            {inGroup ? rejectForm(inGroup) : null}
          </div>
        );
      })}
      {singles.map((r) => (
        <article key={r.id} className="lead-request">
          <header>
            <div>
              <strong>{name(r)}</strong>
              <span className="sub">
                {r.mobile} · {r.projectName} · <Link to={`/brokers/${r.brokerId}`}>{r.brokerName}</Link> · {formatDate(r.createdDate)}
              </span>
              {r.requestedVisit ? <span className="sub">Site visit requested: {formatDate(r.requestedVisit)}</span> : null}
            </div>
            {rejecting === r.id ? (
              rejectForm(r)
            ) : (
              <div className="row-actions">
                <label className="visit-date">
                  Suggest a new visit date (optional)
                  <input
                    className="input"
                    type="date"
                    min={toDateKey(new Date())}
                    value={visits[r.id] ?? ''}
                    onChange={(e) => setVisits((v) => ({ ...v, [r.id]: e.target.value }))}
                  />
                </label>
                <button className="btn btn-primary" disabled={!!busy} onClick={() => approve(r)}>
                  {busy === r.id ? 'Approving…' : 'Approve'}
                </button>
                <button className="btn btn-secondary" disabled={!!busy} onClick={() => startReject(r)}>
                  Reject
                </button>
              </div>
            )}
          </header>
          {r.syncError ? <p className="danger-text">Not sent last time: {r.syncError}</p> : null}
          {r.linked.length ? <RejectedBefore items={r.linked.filter((d) => !d.current)} /> : null}
          <details>
            <summary>All details</summary>
            <LeadDetails request={r} />
          </details>
        </article>
      ))}
      {!rows.length ? (
        <p className="muted" style={{ margin: 0 }}>
          Nothing else is waiting.
        </p>
      ) : null}
    </Card>
  );
}

/** The customer isn't registered, but a lead for them was rejected earlier. */
function RejectedBefore({ items }: { items: LinkedLead[] }) {
  return (
    <div className="earlier">
      <strong>Submitted before and rejected:</strong>
      {items.map((d, i) => (
        <div key={d.id ?? i} className="earlier-item">
          {[d.broker, d.project, d.submitted && `submitted ${formatDate(d.submitted)}`, d.steps.at(-1)?.note].filter(Boolean).join(' · ')}
        </div>
      ))}
    </div>
  );
}

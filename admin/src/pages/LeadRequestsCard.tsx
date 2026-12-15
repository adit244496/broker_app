import { useEffect, useState } from 'react';
import { Link } from 'react-router';
import { leadRequestApi } from '@/api/services';
import { useAuth } from '@/auth';
import { ExpandRow } from '@/components/ExpandRow';
import { Card, EmptyState, ErrorState, Loading } from '@/components/ui';
import { useAsync } from '@/hooks/useAsync';
import type { LeadRequest, LinkedLead } from '@/types';
import { formatDate, toDateKey } from '@/utils/format';
import { DuplicateGroup, LeadDetails, type Settle } from './DuplicateGroup';

const DUPLICATE_REASON = 'This customer is already registered with Ambuja Neotia.';
const name = (r: LeadRequest) => `${r.firstName ?? ''} ${r.lastName}`.trim();

/**
 * Every lead brokers submitted that nobody has approved or rejected yet (admins and the project's
 * HODs and sales managers, here or from their email). Approving creates it in Salesforce. A customer
 * submitted more than once is one entry, to pick which lead stays. One row each, opened for the details.
 */
export function LeadRequestsCard({
  onDecided,
  page,
  onCount,
}: {
  onDecided: () => void;
  /** On the Approvals page, which says so when nothing is waiting. Elsewhere the card is then hidden. */
  page?: boolean;
  /** How many are waiting, for the tab. */
  onCount?: (n: number) => void;
}) {
  const { user } = useAuth();
  const requests = useAsync(() => leadRequestApi.list('Pending'));
  const [busy, setBusy] = useState<string>();
  const [approving, setApproving] = useState<string>();
  const [rejecting, setRejecting] = useState<string>();
  const [open, setOpen] = useState<Set<string>>(new Set());
  const [reason, setReason] = useState('');
  // Site visit dates to suggest instead of the broker's, by request.
  const [visits, setVisits] = useState<Record<string, string>>({});
  const [notice, setNotice] = useState<{ kind: 'success' | 'error'; text: string }>();

  const rows = requests.data ?? [];
  const waiting = requests.data?.length;
  useEffect(() => {
    if (waiting != null) onCount?.(waiting);
  }, [waiting, onCount]);

  const show = (id: string, on: boolean) =>
    setOpen((o) => {
      const next = new Set(o);
      if (on) next.add(id);
      else next.delete(id);
      return next;
    });
  if (requests.error && !requests.data) {
    return (
      <Card title="Leads waiting for approval" className="lead-requests">
        <ErrorState message={requests.error} onRetry={requests.reload} />
      </Card>
    );
  }
  if (page && !requests.data) {
    return (
      <Card>
        <Loading />
      </Card>
    );
  }
  if (!page && !rows.length && !notice) return null;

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
      setApproving(undefined);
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
    setApproving(undefined);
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

  const approveForm = (r: LeadRequest) => (
    <div className="confirm-box">
      <p>Approve {name(r)}’s lead? This sends it to Salesforce.</p>
      <div className="approval-actions" style={{ alignItems: 'flex-end' }}>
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
        <button className="btn btn-success" disabled={!!busy} onClick={() => approve(r)}>
          {busy === r.id ? 'Approving…' : 'Yes, approve'}
        </button>
        <button className="btn btn-ghost" disabled={!!busy} onClick={() => setApproving(undefined)}>
          Cancel
        </button>
      </div>
    </div>
  );

  return (
    <Card
      className="lead-requests"
      title={page ? undefined : `Leads waiting for approval${rows.length ? ` (${rows.length})` : ''}`}
      note="New leads only go to Salesforce once an admin, or an HOD or sales manager of the project, approves them."
    >
      {page ? <p className="section-note">New leads only go to Salesforce once an admin, or an HOD or sales manager of the project, approves them.</p> : null}
      {notice ? (
        <div className={`alert alert-${notice.kind}`} role={notice.kind === 'error' ? 'alert' : 'status'}>
          {notice.text}
        </div>
      ) : null}
      {rows.length ? (
        <ul className="expand-list">
          {[...groups.entries()].map(([id, group]) => {
            const inGroup = group.find((r) => r.id === rejecting);
            return (
              <ExpandRow
                key={id}
                title={name(group[0]!)}
                date={formatDate(group[0]!.createdDate)}
                badge={<span className="badge duplicate-badge">Duplicate</span>}
                open={open.has(id)}
                onToggle={() => show(id, !open.has(id))}
                actions={
                  // Which of the customer's leads stays has to be chosen first.
                  <button className="btn btn-primary btn-small" disabled={open.has(id)} onClick={() => show(id, true)}>
                    Compare and decide
                  </button>
                }
              >
                <DuplicateGroup requests={group} manager={(user?.role ?? 'admin') !== 'admin'} busy={!!busy} onSettle={(s) => settle(group, s)} onReject={startReject} />
                {inGroup ? rejectForm(inGroup) : null}
              </ExpandRow>
            );
          })}
          {singles.map((r) => (
            <ExpandRow
              key={r.id}
              title={name(r)}
              date={formatDate(r.createdDate)}
              open={open.has(r.id)}
              onToggle={() => show(r.id, !open.has(r.id))}
              actions={
                <>
                  <button
                    className="btn btn-success btn-small"
                    disabled={!!busy}
                    onClick={() => {
                      setRejecting(undefined);
                      setApproving(r.id);
                      show(r.id, true);
                    }}
                  >
                    Approve
                  </button>
                  <button
                    className="btn btn-danger btn-small"
                    disabled={!!busy}
                    onClick={() => {
                      startReject(r);
                      show(r.id, true);
                    }}
                  >
                    Reject
                  </button>
                </>
              }
            >
              {approving === r.id ? approveForm(r) : null}
              {rejecting === r.id ? <div className="confirm-box">{rejectForm(r)}</div> : null}
              {r.syncError ? <p className="danger-text">Not sent last time: {r.syncError}</p> : null}
              <p>
                {r.mobile} · {r.projectName} · <Link to={`/brokers/${r.brokerId}`}>{r.brokerName}</Link>
                {r.requestedVisit ? ` · site visit requested: ${formatDate(r.requestedVisit)}` : ''}
              </p>
              {r.linked.length ? <RejectedBefore items={r.linked.filter((d) => !d.current)} /> : null}
              <LeadDetails request={r} />
            </ExpandRow>
          ))}
        </ul>
      ) : page ? (
        <EmptyState title="No leads waiting for approval" />
      ) : (
        <p className="muted" style={{ margin: 0 }}>
          Nothing else is waiting.
        </p>
      )}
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

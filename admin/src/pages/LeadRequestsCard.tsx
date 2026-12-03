import { useState } from 'react';
import { Link } from 'react-router';
import { leadRequestApi } from '@/api/services';
import { useAuth } from '@/auth';
import { Card, ErrorState } from '@/components/ui';
import { useAsync } from '@/hooks/useAsync';
import type { EarlierSubmission, LeadRequest } from '@/types';
import { formatDate, toDateKey } from '@/utils/format';

const DUPLICATE_REASON = 'This customer is already registered with Ambuja Neotia.';
const name = (r: LeadRequest) => `${r.firstName ?? ''} ${r.lastName}`.trim();

/**
 * Every lead brokers submitted that nobody has approved or rejected yet (admins and HODs here,
 * or they and the project's sales managers from their email). Approving creates it in Salesforce. Hidden when nothing is waiting.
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

  const run = async (r: LeadRequest, action: () => Promise<unknown>, success: string) => {
    setBusy(r.id);
    setNotice(undefined);
    try {
      await action();
      setNotice({ kind: 'success', text: success });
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

  const approve = (r: LeadRequest) => {
    if (r.isDuplicate && !window.confirm(`${name(r)} (${r.mobile}) is already registered. Create a second lead in Salesforce anyway?`)) return;
    void run(
      r,
      () => leadRequestApi.approve(r.id, r.isDuplicate, visits[r.id]),
      `${name(r)}'s lead was approved and sent to Salesforce.${visits[r.id] ? ` The broker is told of the new site visit date, ${formatDate(visits[r.id])}.` : ''}`,
    );
  };

  const reject = (r: LeadRequest) => {
    if (reason.trim().length < 3) {
      setNotice({ kind: 'error', text: 'Please enter a reason (the broker sees it).' });
      return;
    }
    void run(r, () => leadRequestApi.reject(r.id, reason.trim()), `${name(r)}'s lead was rejected.`);
  };

  return (
    <Card
      className="lead-requests"
      title={`Leads waiting for approval${rows.length ? ` (${rows.length})` : ''}`}
      note="New leads only go to Salesforce once an admin, an HOD or a sales manager of the project approves them."
    >
      {notice ? (
        <div className={`alert alert-${notice.kind}`} role={notice.kind === 'error' ? 'alert' : 'status'}>
          {notice.text}
        </div>
      ) : null}
      {rows.map((r) => (
        <article key={r.id} className={`lead-request ${r.isDuplicate ? 'is-duplicate' : ''}`}>
          <header>
            <div>
              <strong>{name(r)}</strong> {r.isDuplicate ? <span className="badge duplicate-badge">Duplicate</span> : null}
              <span className="sub">
                {r.mobile} · {r.projectName} · {user?.role === 'hod' ? r.brokerName : <Link to={`/brokers/${r.brokerId}`}>{r.brokerName}</Link>} · {formatDate(r.createdDate)}
              </span>
              {r.requestedVisit ? <span className="sub">Site visit requested: {formatDate(r.requestedVisit)}</span> : null}
            </div>
            {rejecting === r.id ? (
              <div className="reject-inline">
                <input
                  className="input"
                  placeholder="Reason (shown to the broker)"
                  aria-label={`Reason for rejecting ${name(r)}`}
                  value={reason}
                  maxLength={500}
                  autoFocus
                  onChange={(e) => setReason(e.target.value)}
                />
                <button className="btn btn-danger" disabled={!!busy} onClick={() => reject(r)}>
                  Reject
                </button>
                <button className="btn btn-ghost" disabled={!!busy} onClick={() => setRejecting(undefined)}>
                  Cancel
                </button>
              </div>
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
                <button className={`btn ${r.isDuplicate ? 'btn-secondary' : 'btn-primary'}`} disabled={!!busy} onClick={() => approve(r)}>
                  {busy === r.id ? 'Approving…' : r.isDuplicate ? 'Approve duplicate anyway' : 'Approve'}
                </button>
                <button
                  className={`btn ${r.isDuplicate ? 'btn-danger' : 'btn-secondary'}`}
                  disabled={!!busy}
                  onClick={() => {
                    setRejecting(r.id);
                    setReason(r.isDuplicate ? DUPLICATE_REASON : '');
                  }}
                >
                  Reject
                </button>
              </div>
            )}
          </header>
          {r.syncError ? <p className="danger-text">Not sent last time: {r.syncError}</p> : null}
          {r.earlier.length ? <Earlier items={r.earlier} duplicate={r.isDuplicate} /> : null}
          <details>
            <summary>All details</summary>
            <dl className="lead-details">
              {r.details.map((d) => (
                <div key={d.label}>
                  <dt>{d.label}</dt>
                  <dd>{d.value}</dd>
                </div>
              ))}
            </dl>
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

/** What's already there for this customer's mobile number, with each one's history. */
function Earlier({ items, duplicate }: { items: EarlierSubmission[]; duplicate: boolean }) {
  return (
    <div className={`earlier ${duplicate ? 'earlier-duplicate' : ''}`}>
      <strong>
        {duplicate ? 'This mobile number is already registered. Check the history before deciding:' : 'Submitted before and rejected:'}
      </strong>
      {items.map((d, i) => (
        <div key={d.id ?? i} className="earlier-item">
          <div>
            <strong>{d.status}</strong>
            {[d.customer, d.project, d.broker && `by ${d.broker}`, d.submitted && `submitted ${formatDate(d.submitted)}`, d.siteVisit && `site visit ${formatDate(d.siteVisit)}`]
              .filter(Boolean)
              .map((x) => ` · ${x}`)
              .join('')}
            {d.id ? <span className="sub">{d.id}</span> : null}
          </div>
          {d.steps.length ? (
            <ul>
              {d.steps.map((s, j) => (
                <li key={j}>{[formatDate(s.date), s.label, s.by && `by ${s.by}`, s.note].filter(Boolean).join(' · ')}</li>
              ))}
            </ul>
          ) : null}
        </div>
      ))}
    </div>
  );
}

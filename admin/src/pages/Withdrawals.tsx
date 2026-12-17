import { useState } from 'react';
import { Link, useSearchParams } from 'react-router';
import { withdrawalApi } from '@/api/services';
import { Card, EmptyState, ErrorState, Loading, PageHeader } from '@/components/ui';
import { useAsync } from '@/hooks/useAsync';
import type { Withdrawal, WithdrawalFilter, WithdrawalStatus } from '@/types';
import { downloadCsv } from '@/utils/csv';
import { formatDate, formatRupees, toDateKey } from '@/utils/format';

const FILTERS: { value: WithdrawalFilter; label: string }[] = [
  { value: 'open', label: 'To do' },
  { value: 'requested', label: 'New' },
  { value: 'acknowledged', label: 'Approved, not paid yet' },
  { value: 'paid', label: 'Paid' },
  { value: 'rejected', label: 'Rejected' },
  { value: 'cancelled', label: 'Cancelled by the broker' },
  { value: 'all', label: 'All requests' },
];

const STATUS: Record<WithdrawalStatus, { label: string; fg: string; bg: string }> = {
  requested: { label: 'New', fg: '#9A5B00', bg: '#FFF4E5' },
  acknowledged: { label: 'Approved', fg: '#2F6C9C', bg: '#E6F0F8' },
  paid: { label: 'Paid', fg: '#1E7B45', bg: '#E5F6EC' },
  cancelled: { label: 'Cancelled', fg: '#5B6B7C', bg: '#F5F7FA' },
  rejected: { label: 'Rejected', fg: '#B91C1C', bg: '#FEE2E2' },
};

/** Brokers' requests to be paid brokerage: approve or reject each one, transfer the money, then mark it paid. */
export function WithdrawalsPage() {
  const [params, setParams] = useSearchParams();
  const status = (params.get('status') as WithdrawalFilter) || 'open';
  const data = useAsync(() => withdrawalApi.list(status), status);
  const [busy, setBusy] = useState<number>();
  const [paying, setPaying] = useState<Withdrawal>();
  const [reference, setReference] = useState('');
  const [rejecting, setRejecting] = useState<Withdrawal>();
  const [reason, setReason] = useState('');
  const [notice, setNotice] = useState<{ kind: 'success' | 'error'; text: string }>();

  const run = async (w: Withdrawal, action: () => Promise<Withdrawal>, done: (w: Withdrawal) => string) => {
    setBusy(w.id);
    setNotice(undefined);
    try {
      const saved = await action();
      setNotice({ kind: 'success', text: done(saved) });
      setPaying(undefined);
      setRejecting(undefined);
      data.reload();
    } catch (e) {
      setNotice({ kind: 'error', text: (e as Error).message });
    } finally {
      setBusy(undefined);
    }
  };

  const approve = (w: Withdrawal) =>
    run(
      w,
      () => withdrawalApi.acknowledge(w.id),
      () => `Approved ${formatRupees(w.amount)} for ${w.partnerName ?? 'the broker'} (${w.customer ?? 'booking'}). They've been notified. Mark it paid once the transfer is done.`,
    );
  const reject = (w: Withdrawal) =>
    run(
      w,
      () => withdrawalApi.reject(w.id, reason.trim()),
      () => `Rejected ${formatRupees(w.amount)} for ${w.partnerName ?? 'the broker'} (${w.customer ?? 'booking'}). They've been notified with your reason, and can ask again.`,
    );
  /** Opens the form above the table for one request: paying it, or rejecting it. */
  const openForm = (pay?: Withdrawal, decline?: Withdrawal) => {
    setReference('');
    setReason('');
    setNotice(undefined);
    setPaying(pay);
    setRejecting(decline);
    window.scrollTo({ top: 0, behavior: 'smooth' });
  };
  const close = (w: Withdrawal) =>
    run(
      w,
      () => withdrawalApi.close(w.id, reference),
      (s) => `Closed as paid: ${formatRupees(w.amount)} to ${w.partnerName ?? 'the broker'}${s.reference ? ` (reference ${s.reference})` : ''}. They've been notified.${s.opened ? ` That completes the first part, so they can now ask for the remaining ${formatRupees(s.opened)}.` : ''}`,
    );

  const openBill = async (w: Withdrawal, n: number) => {
    // Opened on the click itself (popup blockers), then pointed at the file once it's here.
    const tab = window.open('', '_blank');
    try {
      const url = URL.createObjectURL(await withdrawalApi.openBill(w.id, n));
      if (tab) tab.location.href = url;
      else window.location.href = url;
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch (e) {
      tab?.close();
      setNotice({ kind: 'error', text: (e as Error).message });
    }
  };

  const rows = data.data?.records ?? [];
  const exportCsv = () =>
    downloadCsv(
      `withdrawals-${toDateKey(new Date())}.csv`,
      ['Request', 'Customer', 'Project', 'Broker', 'Amount', 'Requested', 'Status', 'Approved by', 'Approved', 'Paid by', 'Paid', 'Reference', 'Rejected by', 'Rejected', 'Reason', 'Broker note'],
      rows.map((w) => [
        w.id,
        w.customer,
        w.projectName,
        w.partnerName,
        w.amount,
        formatDate(w.createdAt),
        STATUS[w.status].label,
        w.acknowledgedBy,
        formatDate(w.acknowledgedAt),
        w.paidBy,
        formatDate(w.paidAt),
        w.reference,
        w.rejectedBy,
        formatDate(w.rejectedAt),
        w.rejectReason,
        w.note,
      ]),
    );

  return (
    <>
      <PageHeader
        title="Withdrawals"
        subtitle={
          <>
            Brokers ask to be paid the brokerage on a booking here, one booking per request, with bills or photos if they have any. Approve or reject each request, transfer the money, then mark it
            paid. Once a booking’s first part is paid, they can ask for the rest. What’s withdrawable comes from <Link to="/brokerage">Brokerage</Link>.
          </>
        }
        actions={
          <button className="btn btn-secondary" onClick={exportCsv} disabled={!rows.length}>
            Export CSV{rows.length ? ` (${rows.length})` : ''}
          </button>
        }
      />

      {notice ? (
        <div className={`alert alert-${notice.kind}`} role={notice.kind === 'error' ? 'alert' : 'status'}>
          {notice.text}
        </div>
      ) : null}

      {paying ? (
        <Card title={`Mark as paid: ${formatRupees(paying.amount)} to ${paying.partnerName ?? 'the broker'}${paying.customer ? `, for ${paying.customer}’s booking` : ''}`} className="access-editor">
          <div className="settings-form">
            <p className="field-help" style={{ margin: 0 }}>
              Only once the money has been transferred. The broker is notified, with the reference if you add one.
            </p>
            <label className="field" style={{ maxWidth: 320 }}>
              Transfer reference / UTR (optional)
              <input className="input" value={reference} maxLength={100} onChange={(e) => setReference(e.target.value)} placeholder="e.g. UTR4521889" autoFocus />
            </label>
            <div className="settings-actions">
              <button className="btn btn-primary" disabled={busy === paying.id} onClick={() => close(paying)}>
                {busy === paying.id ? 'Saving…' : 'Mark as paid'}
              </button>
              <button className="btn btn-ghost" disabled={busy === paying.id} onClick={() => setPaying(undefined)}>
                Cancel
              </button>
            </div>
          </div>
        </Card>
      ) : null}

      {rejecting ? (
        <Card title={`Reject ${formatRupees(rejecting.amount)} for ${rejecting.partnerName ?? 'the broker'}${rejecting.customer ? `, on ${rejecting.customer}’s booking` : ''}`} className="access-editor">
          <div className="settings-form">
            <label className="field" style={{ maxWidth: 520 }}>
              Reason (the broker sees it)
              <textarea className="input" rows={3} value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} placeholder="e.g. The bill has no GST number" autoFocus />
            </label>
            <p className="field-help" style={{ margin: 0 }}>
              The amount goes back to what they can withdraw on this booking, so they can correct it and ask again.
            </p>
            <div className="settings-actions">
              <button className="btn btn-danger" disabled={busy === rejecting.id || reason.trim().length < 3} onClick={() => reject(rejecting)}>
                {busy === rejecting.id ? 'Saving…' : 'Reject request'}
              </button>
              <button className="btn btn-ghost" disabled={busy === rejecting.id} onClick={() => setRejecting(undefined)}>
                Cancel
              </button>
            </div>
          </div>
        </Card>
      ) : null}

      <section className="card leads-card">
        <div className="filter-bar">
          <select
            className="select"
            aria-label="Show"
            value={status}
            onChange={(e) => {
              const next = new URLSearchParams(params);
              if (e.target.value === 'open') next.delete('status');
              else next.set('status', e.target.value);
              setParams(next, { replace: true });
            }}
          >
            {FILTERS.map((f) => (
              <option key={f.value} value={f.value}>
                {f.label}
              </option>
            ))}
          </select>
        </div>

        {data.error && !data.data ? (
          <ErrorState message={data.error} onRetry={data.reload} />
        ) : !data.data ? (
          <Loading />
        ) : rows.length ? (
          <div className="table-wrap" style={{ opacity: data.loading ? 0.6 : 1 }}>
            <table>
              <thead>
                <tr>
                  <th>Booking</th>
                  <th>Broker</th>
                  <th className="num">Amount</th>
                  <th>Bills</th>
                  <th>Status</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {rows.map((w) => {
                  const s = STATUS[w.status];
                  return (
                    <tr key={w.id}>
                      <td>
                        {w.customer ?? w.leadId}
                        <span className="sub">{w.projectName}</span>
                      </td>
                      <td style={{ whiteSpace: 'normal', maxWidth: 280 }}>
                        {w.partnerName ?? w.partnerId}
                        <span className="sub">
                          Request #{w.id} · {formatDate(w.createdAt)}
                        </span>
                        {w.note ? <span className="sub">“{w.note}”</span> : null}
                      </td>
                      <td className="num">
                        <strong>{formatRupees(w.amount)}</strong>
                        {w.booking && (w.status === 'requested' || w.status === 'acknowledged') ? (
                          <span className="sub" title="This booking's withdrawable brokerage, and what's already paid on it">
                            of {formatRupees(w.booking.withdrawable)} · {formatRupees(w.booking.paid)} paid
                          </span>
                        ) : null}
                      </td>
                      <td>
                        {w.bills.length ? (
                          w.bills.map((name, n) => (
                            <div key={n}>
                              <button type="button" className="link-button" style={{ fontSize: 13, textAlign: 'left', overflowWrap: 'anywhere' }} onClick={() => openBill(w, n)}>
                                {name}
                              </button>
                            </div>
                          ))
                        ) : (
                          <span className="muted">None</span>
                        )}
                      </td>
                      <td>
                        <span className="badge" style={{ color: s.fg, background: s.bg }}>
                          {s.label}
                        </span>
                        {w.status === 'acknowledged' ? (
                          <span className="sub">
                            by {w.acknowledgedBy}, {formatDate(w.acknowledgedAt)}
                          </span>
                        ) : w.status === 'paid' ? (
                          <span className="sub">
                            {formatDate(w.paidAt)} by {w.paidBy}
                            {w.reference ? ` · ${w.reference}` : ''}
                          </span>
                        ) : w.status === 'cancelled' ? (
                          <span className="sub">{formatDate(w.cancelledAt)}</span>
                        ) : w.status === 'rejected' ? (
                          <span className="sub" style={{ whiteSpace: 'normal', maxWidth: 220 }}>
                            {formatDate(w.rejectedAt)} by {w.rejectedBy}: {w.rejectReason}
                          </span>
                        ) : null}
                      </td>
                      <td className="num">
                        {w.status === 'requested' || w.status === 'acknowledged' ? (
                          <div className="row-actions">
                            <button
                              className="btn btn-primary btn-small"
                              disabled={busy != null || paying?.id === w.id}
                              onClick={() => (w.status === 'requested' ? approve(w) : openForm(w))}
                            >
                              {busy === w.id ? 'Saving…' : w.status === 'requested' ? 'Approve' : 'Mark as paid'}
                            </button>
                            <button className="btn btn-secondary btn-small" disabled={busy != null || rejecting?.id === w.id} onClick={() => openForm(undefined, w)}>
                              Reject
                            </button>
                          </div>
                        ) : null}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : (
          <EmptyState
            title={status === 'open' ? 'Nothing to do' : 'No requests'}
            message={status === 'open' ? 'New withdrawal requests from brokers show here.' : 'Try another filter.'}
          />
        )}
      </section>
    </>
  );
}

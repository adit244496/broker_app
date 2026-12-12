import { useState } from 'react';
import { useSearchParams } from 'react-router';
import { brokerageApi, projectApi } from '@/api/services';
import { EmptyState, ErrorState, Loading, PageHeader, StatTile } from '@/components/ui';
import { useAsync } from '@/hooks/useAsync';
import type { BrokerageFilter, BrokerageRecord, BrokerageStatus } from '@/types';
import { downloadCsv } from '@/utils/csv';
import { formatDate, formatRupees, toDateKey } from '@/utils/format';

const FILTERS: { value: BrokerageFilter; label: string }[] = [
  { value: 'all', label: 'All bookings' },
  { value: 'on_hold', label: 'Hold to release' },
  { value: 'released', label: 'Fully withdrawable' },
  { value: 'pending', label: 'Waiting for amount or rate' },
  { value: 'cancelled', label: 'Cancelled' },
];

const STATUS: Record<BrokerageStatus, { label: string; fg: string; bg: string }> = {
  on_hold: { label: 'Part on hold', fg: '#9A5B00', bg: '#FFF4E5' },
  released: { label: 'Fully withdrawable', fg: '#1E7B45', bg: '#E5F6EC' },
  awaiting_amount: { label: 'No booking amount yet', fg: '#5B6B7C', bg: '#F5F7FA' },
  awaiting_rate: { label: 'No brokerage % yet', fg: '#5B6B7C', bg: '#F5F7FA' },
  cancelled: { label: 'Booking cancelled', fg: '#B91C1C', bg: '#FEE2E2' },
};

function StatusPill({ status }: { status: BrokerageStatus }) {
  const s = STATUS[status];
  return (
    <span className="badge" style={{ color: s.fg, background: s.bg }}>
      {s.label}
    </span>
  );
}

/** Brokerage earned on bookings. Brokers withdraw part of it at booking; the rest is held until released here. */
export function BrokeragePage() {
  const [params, setParams] = useSearchParams();
  const status = (params.get('status') as BrokerageFilter) || 'all';
  const projectId = params.get('project') ?? '';
  const data = useAsync(() => brokerageApi.list({ status, projectId }), `${status}|${projectId}`);
  const projects = useAsync(() => projectApi.list());
  const [busy, setBusy] = useState<string>();
  const [notice, setNotice] = useState<{ kind: 'success' | 'error'; text: string }>();

  const setParam = (name: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value && value !== 'all') next.set(name, value);
    else next.delete(name);
    setParams(next, { replace: true });
  };

  const release = async (r: BrokerageRecord) => {
    const who = r.partnerName ?? 'the broker';
    if (!window.confirm(`Release ${formatRupees(r.onHold)} on hold for ${r.customer ?? 'this booking'}? ${who} can then withdraw the full ${formatRupees(r.brokerage)}.`)) return;
    setBusy(r.leadId);
    setNotice(undefined);
    try {
      await brokerageApi.release(r.leadId);
      setNotice({ kind: 'success', text: `Released. ${who} can now withdraw the full ${formatRupees(r.brokerage)} and has been notified.` });
      data.reload();
    } catch (e) {
      setNotice({ kind: 'error', text: (e as Error).message });
    } finally {
      setBusy(undefined);
    }
  };

  const rows = data.data?.records ?? [];
  const sum = data.data?.summary;

  const exportCsv = () =>
    downloadCsv(
      `brokerage-${toDateKey(new Date())}.csv`,
      ['Customer', 'Project', 'Broker', 'Booked', 'Booking amount', 'Brokerage %', 'Brokerage', 'Withdrawable', 'On hold', 'Status', 'Released by', 'Released on'],
      rows.map((r) => [
        r.customer,
        r.projectName,
        r.partnerName,
        formatDate(r.bookedAt),
        r.bookingAmount,
        r.brokeragePercent,
        r.brokerage,
        r.withdrawable,
        r.onHold,
        STATUS[r.status].label,
        r.holdReleasedBy,
        formatDate(r.holdReleasedAt),
      ]),
    );

  return (
    <>
      <PageHeader
        title="Brokerage"
        subtitle="Brokerage on every booking, at the project's rate when it was booked. Brokers can withdraw part of it straight away; release the rest here when it's due. Payments are made outside the app."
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

      {sum ? (
        <div className="stats stats-4">
          <StatTile label="Total brokerage" value={formatRupees(sum.totalBrokerage)} hint={`${sum.bookings} booking${sum.bookings === 1 ? '' : 's'}`} />
          <StatTile label="Withdrawable" value={formatRupees(sum.withdrawable)} hint="Brokers can withdraw now" />
          <StatTile label="On hold" value={formatRupees(sum.onHold)} hint="Until released here" accent={sum.onHold > 0} />
          <StatTile
            label="Not worked out yet"
            value={sum.pending}
            hint={sum.cancelled ? `${sum.cancelled} cancelled` : 'No booking amount or brokerage % yet'}
          />
        </div>
      ) : null}

      <section className="card leads-card">
        <div className="filter-bar">
          <select className="select" aria-label="Show" value={status} onChange={(e) => setParam('status', e.target.value)}>
            {FILTERS.map((f) => (
              <option key={f.value} value={f.value}>
                {f.label}
              </option>
            ))}
          </select>
          <select className="select" aria-label="Project" value={projectId} onChange={(e) => setParam('project', e.target.value)}>
            <option value="">All projects</option>
            {(projects.data ?? []).map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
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
                  <th>Customer</th>
                  <th>Broker</th>
                  <th className="num">Booking</th>
                  <th className="num">Brokerage</th>
                  <th className="num">Withdrawable</th>
                  <th className="num">On hold</th>
                  <th>Status</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.leadId}>
                    <td>
                      {r.customer ?? <span className="muted">—</span>}
                      <span className="sub">{r.projectName}</span>
                    </td>
                    <td>
                      {r.partnerName ?? <span className="muted">—</span>}
                      <span className="sub">Booked {formatDate(r.bookedAt)}</span>
                    </td>
                    <td className="num">{formatRupees(r.bookingAmount)}</td>
                    <td className="num">
                      {formatRupees(r.brokerage)}
                      {r.brokeragePercent != null ? <span className="sub">{r.brokeragePercent}%</span> : null}
                    </td>
                    <td className="num">
                      {formatRupees(r.withdrawable)}
                      {r.status === 'on_hold' && r.withdrawablePercent != null ? <span className="sub">{r.withdrawablePercent}%</span> : null}
                    </td>
                    <td className="num">{r.status === 'on_hold' ? formatRupees(r.onHold) : <span className="muted">—</span>}</td>
                    <td>
                      <StatusPill status={r.status} />
                      {r.status === 'released' && r.holdReleasedBy ? (
                        <span className="sub">
                          by {r.holdReleasedBy}, {formatDate(r.holdReleasedAt)}
                        </span>
                      ) : null}
                    </td>
                    <td className="num">
                      {r.status === 'on_hold' ? (
                        <button className="btn btn-primary btn-small" disabled={!!busy} onClick={() => release(r)}>
                          {busy === r.leadId ? 'Releasing…' : 'Release hold'}
                        </button>
                      ) : null}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <EmptyState
            title={status === 'all' && !projectId ? 'No bookings yet' : 'Nothing matches'}
            message={
              status === 'all' && !projectId
                ? 'When Salesforce marks a lead’s opportunity Booked, it shows here with its brokerage.'
                : 'Try another filter.'
            }
          />
        )}
      </section>
    </>
  );
}

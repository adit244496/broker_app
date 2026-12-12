import { useState } from 'react';
import { projectApi } from '@/api/services';
import { Card } from '@/components/ui';
import type { BrokerageTerms, ProjectWithAccess } from '@/types';
import { formatDate, formatRupees } from '@/utils/format';

/** "2%", "Not set". */
export function brokerageLabel(t: BrokerageTerms) {
  return t.brokeragePercent == null ? 'Not set' : `${t.brokeragePercent}%`;
}

const parse = (v: string) => (v.trim() === '' ? undefined : Number(v));
const valid = (n?: number) => n == null || (Number.isFinite(n) && n >= 0 && n <= 100 && Math.abs(Math.round(n * 100) - n * 100) < 1e-9);

/**
 * A project's brokerage: the % of the booking amount (admins only) and how much of it brokers can withdraw once the
 * booking is confirmed (admins and the project's sales managers). New terms apply to bookings from now on.
 */
export function ProjectBrokerageEditor({
  project,
  isAdmin,
  onCancel,
  onSaved,
}: {
  project: ProjectWithAccess;
  isAdmin: boolean;
  onCancel: () => void;
  onSaved: (terms: BrokerageTerms) => void;
}) {
  const t = project.brokerage;
  const [rate, setRate] = useState(t.brokeragePercent == null ? '' : String(t.brokeragePercent));
  const [release, setRelease] = useState(String(t.withdrawablePercent));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();

  const rateN = parse(rate);
  const releaseN = parse(release);
  // A rate once set can be changed, not removed.
  const ok = valid(rateN) && !(rateN == null && t.brokeragePercent != null) && releaseN != null && valid(releaseN);
  const changed = (isAdmin && rateN !== (t.brokeragePercent ?? undefined)) || releaseN !== t.withdrawablePercent;
  // An example on ₹1 crore, so the split is easy to check.
  const example = ok && rateN != null ? (10_000_000 * rateN) / 100 : undefined;

  const save = async () => {
    setBusy(true);
    setError(undefined);
    try {
      const body: { brokeragePercent?: number; withdrawablePercent?: number } = {};
      if (isAdmin && rateN !== (t.brokeragePercent ?? undefined)) body.brokeragePercent = rateN;
      if (releaseN !== t.withdrawablePercent) body.withdrawablePercent = releaseN;
      onSaved(await projectApi.setBrokerage(project.id, body));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card title={`Brokerage for ${project.name}`} className="access-editor">
      <div className="settings-form">
        <p className="field-help" style={{ margin: 0 }}>
          Brokers earn this % of the booking amount Salesforce sends when the opportunity is booked. Once the booking is confirmed they can withdraw the
          withdrawable part; the rest stays on hold until an admin or the project’s sales manager releases it on the Brokerage page. Changes apply to
          bookings from now on; earlier bookings keep their terms.
        </p>
        {error ? (
          <div className="alert alert-error" role="alert" style={{ margin: 0 }}>
            {error}
          </div>
        ) : null}
        <label className="field">
          <span className="field-label">Brokerage (% of booking amount)</span>
          <input
            className="input"
            type="number"
            inputMode="decimal"
            min={0}
            max={100}
            step={0.01}
            value={rate}
            disabled={!isAdmin}
            placeholder="e.g. 2"
            onChange={(e) => setRate(e.target.value)}
            style={{ maxWidth: 160 }}
          />
          {!isAdmin ? <span className="field-help">Only admins change the brokerage %.</span> : null}
          {rateN != null && !valid(rateN) ? <span className="field-help danger-text">From 0 to 100, with at most 2 decimals.</span> : null}
        </label>
        <label className="field">
          <span className="field-label">Withdrawable once booked (%)</span>
          <input
            className="input"
            type="number"
            inputMode="decimal"
            min={0}
            max={100}
            step={0.01}
            value={release}
            onChange={(e) => setRelease(e.target.value)}
            style={{ maxWidth: 160 }}
          />
          {releaseN == null || !valid(releaseN) ? (
            <span className="field-help danger-text">From 0 to 100, with at most 2 decimals.</span>
          ) : (
            <span className="field-help">{Math.round((100 - releaseN) * 100) / 100}% is held until released.</span>
          )}
        </label>
        {example != null && releaseN != null ? (
          <p className="field-help" style={{ margin: 0 }}>
            On a booking of ₹1 crore: brokerage {formatRupees(example)}, of which {formatRupees(Math.round(example * releaseN) / 100)} can be withdrawn
            at once and {formatRupees(Math.round(example * (100 - releaseN)) / 100)} is held.
          </p>
        ) : null}
        {t.updatedBy ? (
          <p className="muted" style={{ margin: 0, fontSize: 12 }}>
            Last changed by {t.updatedBy}
            {t.updatedAt ? `, ${formatDate(t.updatedAt)}` : ''}
          </p>
        ) : null}
        <div className="settings-actions">
          <button className="btn btn-primary" disabled={busy || !ok || !changed} onClick={save}>
            {busy ? 'Saving…' : 'Save'}
          </button>
          <button className="btn btn-ghost" disabled={busy} onClick={onCancel}>
            Cancel
          </button>
        </div>
      </div>
    </Card>
  );
}

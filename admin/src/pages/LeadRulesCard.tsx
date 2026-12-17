import { useEffect, useState } from 'react';
import { settingsApi } from '@/api/services';
import { MoreHelp, Notice, SettingsSection, type NoticeMessage, type SectionStatus } from '@/components/settings';
import { ErrorState, Loading } from '@/components/ui';
import { useAsync } from '@/hooks/useAsync';
import type { LeadRules } from '@/types';
import { formatDate } from '@/utils/format';

const TITLE = 'Lead rules';
const DESCRIPTION = 'Which customers brokers can’t submit as a new lead, in any project.';
const MAX_DAYS = 365;

/** How long after a site visit nobody may submit the customer again. A booked customer is always refused. */
export function LeadRulesCard({ onStatus }: { onStatus: (s: SectionStatus) => void }) {
  const settings = useAsync(() => settingsApi.getLeadRules());
  if (settings.data) return <RulesForm initial={settings.data} onStatus={onStatus} />;
  return (
    <SettingsSection title={TITLE} description={DESCRIPTION}>
      {settings.error ? <ErrorState message={settings.error} onRetry={settings.reload} /> : <Loading />}
    </SettingsSection>
  );
}

function RulesForm({ initial, onStatus }: { initial: LeadRules; onStatus: (s: SectionStatus) => void }) {
  const [current, setCurrent] = useState(initial);
  const [days, setDays] = useState(String(initial.blockAfterVisitDays));
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<NoticeMessage>();

  const value = days.trim() === '' ? NaN : Number(days);
  const valid = Number.isInteger(value) && value >= 0 && value <= MAX_DAYS;
  const changed = value !== current.blockAfterVisitDays;

  const save = async () => {
    if (!valid) return;
    setBusy(true);
    setNotice(undefined);
    try {
      const saved = await settingsApi.saveLeadRules(value);
      setCurrent(saved);
      setDays(String(saved.blockAfterVisitDays));
      setNotice({ kind: 'success', text: 'Saved. It applies to the next lead a broker submits.' });
    } catch (err) {
      setNotice({ kind: 'error', text: (err as Error).message });
    } finally {
      setBusy(false);
    }
  };

  const saved = `${current.updatedBy ? ` by ${current.updatedBy}` : ''}${current.updatedAt ? ` on ${formatDate(current.updatedAt)}` : ''}`;
  const n = current.blockAfterVisitDays;
  const label = changed ? 'Unsaved' : n ? `${n} day${n === 1 ? '' : 's'} after a visit` : 'Visits don’t block';
  const tone = changed ? 'warning' : 'neutral';

  useEffect(() => onStatus({ label, tone }), [label, tone, onStatus]);

  return (
    <SettingsSection title={TITLE} description={DESCRIPTION} status={{ label, tone }} meta={saved ? `Saved${saved}` : undefined}>
      <div className="settings-form">
        <Notice notice={notice} />

        <h3 className="settings-group">Booked customers</h3>
        <p className="field-help" style={{ marginTop: 0 }}>
          Always refused: once any lead for the customer’s mobile reached <strong>Booked</strong> or <strong>Closed Won</strong>, at any
          time and in any project. Booking Cancelled doesn’t count.
        </p>

        <h3 className="settings-group">Site visits</h3>
        <label className="field" style={{ maxWidth: 260 }}>
          Refuse new leads until (days after the visit)
          <input
            className="input"
            type="number"
            inputMode="numeric"
            min={0}
            max={MAX_DAYS}
            step={1}
            value={days}
            onChange={(e) => (setDays(e.target.value), setNotice(undefined))}
            aria-invalid={!valid}
          />
        </label>
        <p className="field-help">
          {!valid
            ? `Enter a whole number of days, from 0 to ${MAX_DAYS}.`
            : value === 0
              ? 'A site visit doesn’t stop other leads for the customer.'
              : `Once a lead reaches the Site Visit stage in Salesforce, nobody can submit that customer again, in any project, until ${value} day${value === 1 ? '' : 's'} after the visit date.`}
        </p>

        <MoreHelp title="What does the broker see?">
          “This customer is already registered with Ambuja Neotia.” For a site visit it adds the date they can submit the customer
          again. The broker isn’t told why, or which broker has the customer, and nothing reaches the approval list. What counts is the
          Opportunity’s stage in Salesforce: Site Visit, Visit Confirmed, Visit Done or later. A date the broker only asked for doesn’t block.
        </MoreHelp>

        <div className="settings-actions">
          <button className="btn btn-primary" type="button" onClick={save} disabled={busy || !changed || !valid}>
            {busy ? 'Saving…' : 'Save'}
          </button>
        </div>
      </div>
    </SettingsSection>
  );
}

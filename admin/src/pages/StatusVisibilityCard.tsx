import { useEffect, useState } from 'react';
import { settingsApi } from '@/api/services';
import { MoreHelp, Notice, SettingsSection, type NoticeMessage, type SectionStatus } from '@/components/settings';
import { ErrorState, Loading } from '@/components/ui';
import { useAsync } from '@/hooks/useAsync';
import type { StatusOption, StatusVisibility } from '@/types';
import { formatDate } from '@/utils/format';

const TITLE = 'Statuses shown to brokers';
const DESCRIPTION = 'Choose which Salesforce statuses brokers see in the app. Untick the ones they shouldn’t.';

/** Which Salesforce Lead statuses and Opportunity stages brokers see in the app. All are shown by default. */
export function StatusVisibilityCard({ onStatus }: { onStatus: (s: SectionStatus) => void }) {
  const settings = useAsync(() => settingsApi.getStatusVisibility());
  if (settings.data) return <StatusForm initial={settings.data} onStatus={onStatus} />;
  return (
    <SettingsSection title={TITLE} description={DESCRIPTION}>
      {settings.error ? <ErrorState message={settings.error} onRetry={settings.reload} /> : <Loading />}
    </SettingsSection>
  );
}

function StatusForm({ initial, onStatus }: { initial: StatusVisibility; onStatus: (s: SectionStatus) => void }) {
  const [current, setCurrent] = useState(initial);
  const [statuses, setStatuses] = useState<StatusOption[]>(initial.leadStatuses);
  const [stages, setStages] = useState<StatusOption[]>(initial.opportunityStages);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<NoticeMessage>();

  const hidden = (list: StatusOption[]) => list.filter((s) => !s.visible).map((s) => s.value);
  const changed =
    hidden(statuses).join('|') !== hidden(current.leadStatuses).join('|') ||
    hidden(stages).join('|') !== hidden(current.opportunityStages).join('|');

  const save = async () => {
    setBusy(true);
    setNotice(undefined);
    try {
      const saved = await settingsApi.saveStatusVisibility({ hiddenStatuses: hidden(statuses), hiddenStages: hidden(stages) });
      setCurrent(saved);
      setStatuses(saved.leadStatuses);
      setStages(saved.opportunityStages);
      setNotice({ kind: 'success', text: 'Saved. Brokers see the change the next time their leads refresh.' });
    } catch (err) {
      setNotice({ kind: 'error', text: (err as Error).message });
    } finally {
      setBusy(false);
    }
  };

  const saved = `${current.updatedBy ? ` by ${current.updatedBy}` : ''}${current.updatedAt ? ` on ${formatDate(current.updatedAt)}` : ''}`;
  const hiddenCount = hidden(current.leadStatuses).length + hidden(current.opportunityStages).length;

  const label = changed ? 'Unsaved' : hiddenCount ? `${hiddenCount} hidden` : 'All shown';
  const tone = changed ? 'warning' : 'neutral';

  useEffect(() => onStatus({ label, tone }), [label, tone, onStatus]);

  return (
    <SettingsSection title={TITLE} description={DESCRIPTION} status={{ label, tone }} meta={saved ? `Saved${saved}` : undefined}>
      <div className="settings-form" style={{ maxWidth: 'none' }}>
        <MoreHelp title="What happens to leads in a hidden status?">
          The broker keeps seeing the last status that isn’t hidden. Hidden steps are left out of the lead’s history, and brokers get
          no notification for them.
        </MoreHelp>
        <Notice notice={notice} />

        <div className="status-groups">
          <StatusGroup title="Lead statuses" help="Under Leads in the app" options={statuses} onChange={(v) => (setStatuses(v), setNotice(undefined))} />
          <StatusGroup title="Opportunity stages" help="Under Opportunities in the app" options={stages} onChange={(v) => (setStages(v), setNotice(undefined))} />
        </div>

        <div className="settings-actions">
          <button className="btn btn-primary" type="button" onClick={save} disabled={busy || !changed}>
            {busy ? 'Saving…' : 'Save'}
          </button>
        </div>
      </div>
    </SettingsSection>
  );
}

function StatusGroup({
  title,
  help,
  options,
  onChange,
}: {
  title: string;
  help: string;
  options: StatusOption[];
  onChange: (v: StatusOption[]) => void;
}) {
  const shown = options.filter((o) => o.visible).length;
  const setAll = (visible: boolean) => onChange(options.map((o) => ({ ...o, visible })));
  return (
    <div className="status-group">
      <div className="status-group-head">
        <div>
          <h3>{title}</h3>
          <small className="muted">
            {help} · {shown} of {options.length} shown
          </small>
        </div>
        <button type="button" onClick={() => setAll(shown !== options.length)}>
          {shown === options.length ? 'Hide all' : 'Show all'}
        </button>
      </div>
      <div className="status-list">
        {options.map((o) => (
          <label key={o.value} className="settings-check">
            <input
              type="checkbox"
              checked={o.visible}
              onChange={(e) => onChange(options.map((x) => (x.value === o.value ? { ...x, visible: e.target.checked } : x)))}
            />
            <span>
              <span>{o.value}</span>
            </span>
          </label>
        ))}
      </div>
    </div>
  );
}

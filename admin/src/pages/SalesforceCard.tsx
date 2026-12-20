import { useEffect, useState } from 'react';
import { settingsApi } from '@/api/services';
import { MoreHelp, Notice, SettingsSection, type NoticeMessage, type SectionStatus } from '@/components/settings';
import { ErrorState, Loading } from '@/components/ui';
import { useAsync } from '@/hooks/useAsync';
import type { ActivityCounts, SalesforceStatus } from '@/types';
import { formatDate } from '@/utils/format';
import { SalesforceCredentialsSection } from './SalesforceCredentials';

const TITLE = 'Salesforce';
const DESCRIPTION = 'Which Salesforce org the app is connected to, and data in the app that this org doesn’t have.';

/** Settings -> Salesforce: the org connected (sandbox or production), and removing data left from another org. */
export function SalesforceCard({ onStatus }: { onStatus: (s: SectionStatus) => void }) {
  const loaded = useAsync(() => settingsApi.getSalesforce());
  if (loaded.data) return <SalesforceView initial={loaded.data} onStatus={onStatus} />;
  return (
    <SettingsSection title={TITLE} description={DESCRIPTION}>
      {loaded.error ? <ErrorState message={loaded.error} onRetry={loaded.reload} /> : <Loading />}
    </SettingsSection>
  );
}

function plural(n: number, one: string, many = `${one}s`) {
  return `${n} ${n === 1 ? one : many}`;
}

function activityText(a: ActivityCounts) {
  const parts = [
    a.leads ? plural(a.leads, 'lead') : '',
    a.leadRequests ? plural(a.leadRequests, 'lead waiting for approval', 'leads waiting for approval') : '',
    a.bookings ? plural(a.bookings, 'booking') : '',
    a.withdrawals ? plural(a.withdrawals, 'withdrawal request') : '',
  ].filter(Boolean);
  return parts.length ? parts.join(', ') : 'no leads or withdrawals';
}

function statusOf(s: SalesforceStatus): SectionStatus {
  if (s.mode === 'mock') return { label: 'Demo data', tone: 'warning' };
  if (!s.connected) return { label: 'Not connected', tone: 'warning' };
  return { label: s.org?.sandbox ? 'Sandbox' : 'Production', tone: s.org?.sandbox ? 'warning' : 'success' };
}

function SalesforceView({ initial, onStatus }: { initial: SalesforceStatus; onStatus: (s: SectionStatus) => void }) {
  const [s, setS] = useState(initial);
  const [checking, setChecking] = useState(false);
  const [notice, setNotice] = useState<NoticeMessage>();
  const status = statusOf(s);
  const { label, tone } = status;

  useEffect(() => onStatus({ label, tone }), [label, tone, onStatus]);

  const check = async () => {
    setChecking(true);
    setNotice(undefined);
    try {
      setS(await settingsApi.getSalesforce());
    } catch (err) {
      setNotice({ kind: 'error', text: (err as Error).message });
    } finally {
      setChecking(false);
    }
  };

  const brokers = s.notInOrg?.brokers;
  const projects = s.notInOrg?.projects;
  const nothingOld = brokers?.count === 0 && projects?.count === 0;
  const recorded = s.recordedOrg;

  return (
    <SettingsSection title={TITLE} description={DESCRIPTION} status={status}>
      <div className="settings-form" style={{ maxWidth: 860 }}>
        <Notice notice={notice} />

        <SalesforceCredentialsSection onSwitched={check} />

        <h3 className="settings-group">Connection</h3>
        {s.mode === 'mock' ? (
          <div className="alert alert-warning" role="status" style={{ margin: 0 }}>
            The server uses built-in demo data (SALESFORCE_MODE=mock), not Salesforce. Save credentials above and switch to them.
          </div>
        ) : !s.connected ? (
          <div className="alert alert-error" role="alert" style={{ margin: 0 }}>
            Can’t connect to Salesforce: {s.error}. Check the credentials above (or, if the server uses its .env file, SALESFORCE_TOKEN_URL,
            SALESFORCE_CLIENT_ID and SALESFORCE_CLIENT_SECRET there).
          </div>
        ) : (
          <>
            {s.org?.sandbox ? (
              <div className="alert alert-warning" role="status" style={{ margin: 0 }}>
                This is a <strong>sandbox</strong> (test org). Real brokers’ leads would not reach your production Salesforce.
              </div>
            ) : null}
            <dl className="kv-list">
              <dt>Environment</dt>
              <dd>
                <span className={`pill ${s.org?.sandbox ? 'pill-warning' : 'pill-success'}`}>{s.org?.sandbox ? 'Sandbox' : 'Production'}</span>
              </dd>
              <dt>Org</dt>
              <dd>
                {s.org?.instanceUrl}
                {s.org?.orgId ? <span className="muted"> · Org ID {s.org.orgId}</span> : null}
              </dd>
              <dt>Login URL</dt>
              <dd>{s.org?.loginUrl}</dd>
              <dt>In Salesforce now</dt>
              <dd>
                {s.salesforce?.brokers == null ? 'Broker accounts can’t be listed' : plural(s.salesforce.brokers, 'broker account')} ·{' '}
                {s.salesforce?.projects == null ? 'projects can’t be listed' : `${plural(s.salesforce.projects, 'project')} shown in the app`}
              </dd>
              <dt>Data confirmed for</dt>
              <dd>
                {recorded
                  ? `${recorded.sandbox ? 'Sandbox' : 'Production'} ${recorded.orgId ?? ''}, on ${formatDate(recorded.since)}${recorded.by ? ` by ${recorded.by}` : ''}`
                  : 'Not confirmed yet'}
              </dd>
            </dl>
            {s.error ? (
              <div className="alert alert-error" role="alert" style={{ margin: 0 }}>
                {s.error}
              </div>
            ) : null}
            {s.orgChanged ? (
              <div className="alert alert-warning" role="status" style={{ margin: 0 }}>
                The server now uses a different Salesforce org from the one confirmed earlier. Each org’s brokers and their data show only
                while the server uses that org.
              </div>
            ) : null}
          </>
        )}
        <p className="field-help" style={{ marginTop: 0 }}>
          Projects and broker accounts are read from Salesforce on every request, so after switching credentials they come from the new org
          straight away.
        </p>
        <div className="settings-actions" style={{ justifyContent: 'flex-start' }}>
          <button className="btn" type="button" onClick={check} disabled={checking}>
            {checking ? 'Checking…' : 'Check again'}
          </button>
        </div>

        {s.connected && s.mode === 'live' ? (
          <>
            <h3 className="settings-group">Data of the other org</h3>
            <p className="field-help" style={{ marginTop: 0 }}>
              The app keeps its own copy of brokers’ logins and registrations, the leads they submitted, bookings, withdrawals and each project’s
              setup: {activityText(s.totals)} in total, from {plural(s.brokersInDatabase, 'broker')}. The portal and the app show only the
              brokers of the org this server uses, with their leads, bookings and withdrawals. The ones below belong to the other org (the
              sandbox, when this is production): they are kept, and show again when you switch to that org.
            </p>

            {brokers == null ? (
              <p className="field-help">Salesforce doesn’t list its broker accounts, so leftover brokers can’t be found.</p>
            ) : (
              <OldList
                title={brokers.count ? `${plural(brokers.count, 'broker')} not in this org` : 'Brokers: all in this org'}
                help={brokers.count ? `With ${activityText(brokers.activity)}.` : undefined}
                rows={brokers.items.map((b) => [b.name || 'Unknown name', b.mobile || '—', b.id, plural(b.leads, 'lead')])}
                head={['Broker', 'Mobile', 'Salesforce ID', 'Leads']}
                more={brokers.count - brokers.items.length}
              />
            )}
            {projects == null ? null : (
              <OldList
                title={projects.count ? `${plural(projects.count, 'project')} not shown by this org` : 'Projects: all in this org'}
                help={
                  projects.count
                    ? `With ${activityText(projects.activity)}. A project that is in this org but only hidden from the app right now is listed too.`
                    : undefined
                }
                rows={projects.items.map((p) => [p.name || 'Name not known', p.id, p.hasSetup ? 'Visibility, HODs, brokerage or uploads' : '—', plural(p.leads, 'lead')])}
                head={['Project', 'Salesforce ID', 'Set up in the portal', 'Leads']}
                more={projects.count - projects.items.length}
              />
            )}

            <CleanUp status={s} onDone={(next, text) => (setS(next), setNotice({ kind: 'success', text }))} />

            {nothingOld && (!recorded || s.orgChanged) ? (
              <ConfirmOrg onDone={(next) => (setS(next), setNotice({ kind: 'success', text: 'Recorded: the app’s data belongs to this org.' }))} />
            ) : null}
          </>
        ) : null}
      </div>
    </SettingsSection>
  );
}

function OldList({ title, help, head, rows, more }: { title: string; help?: string; head: string[]; rows: string[][]; more: number }) {
  return (
    <div>
      <p style={{ margin: '4px 0', fontWeight: 600 }}>{title}</p>
      {help ? <p className="field-help" style={{ margin: '0 0 8px' }}>{help}</p> : null}
      {rows.length ? (
        <div className="table-wrap" style={{ margin: 0, padding: 0 }}>
          <table>
            <thead>
              <tr>
                {head.map((h) => (
                  <th key={h}>{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.join('|')}>
                  {r.map((c, i) => (
                    <td key={i}>{c}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
          {more > 0 ? <p className="table-foot">And {more} more.</p> : null}
        </div>
      ) : null}
    </div>
  );
}

function CleanUp({ status: s, onDone }: { status: SalesforceStatus; onDone: (s: SalesforceStatus, text: string) => void }) {
  const [brokers, setBrokers] = useState(false);
  const [projects, setProjects] = useState(false);
  const [allActivity, setAllActivity] = useState(false);
  const [confirm, setConfirm] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();

  const oldBrokers = s.notInOrg?.brokers?.count ?? 0;
  const oldProjects = s.notInOrg?.projects?.count ?? 0;
  const anyActivity = Object.values(s.totals).some(Boolean);
  if (!oldBrokers && !oldProjects && !anyActivity) return null;

  const chosen = brokers || projects || allActivity;
  const ready = chosen && confirm.trim().toUpperCase() === 'DELETE';

  const run = async () => {
    if (!ready) return;
    setBusy(true);
    setError(undefined);
    try {
      const { removed: r, status } = await settingsApi.cleanSalesforce({ brokers, projects, allActivity, confirm });
      const parts = [
        r.brokers ? plural(r.brokers, 'broker') : '',
        r.projects ? `the setup of ${plural(r.projects, 'project')}` : '',
        activityText(r),
      ].filter(Boolean);
      setBrokers(false), setProjects(false), setAllActivity(false), setConfirm('');
      onDone(status, `Removed ${parts.join(', ')}.`);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <h3 className="settings-group">Remove data for good (optional)</h3>
      <p className="field-help" style={{ marginTop: 0 }}>
        Only if you won’t need it in the other org any more: switching already hides it.
      </p>
      {error ? (
        <div className="alert alert-error" role="alert" style={{ margin: 0 }}>
          {error}
        </div>
      ) : null}
      {oldBrokers ? (
        <label className="check-row">
          <input type="checkbox" checked={brokers} onChange={(e) => setBrokers(e.target.checked)} />
          The {plural(oldBrokers, 'broker')} not in this org, with their logins, registrations, leads and withdrawals
        </label>
      ) : null}
      {oldProjects ? (
        <label className="check-row">
          <input type="checkbox" checked={projects} onChange={(e) => setProjects(e.target.checked)} />
          The setup of the {plural(oldProjects, 'project')} not shown by this org, with their leads
        </label>
      ) : null}
      {anyActivity ? (
        <label className="check-row">
          <input type="checkbox" checked={allActivity} onChange={(e) => setAllActivity(e.target.checked)} />
          All leads, bookings and withdrawals ({activityText(s.totals)}): start from scratch
        </label>
      ) : null}
      <p className="field-help" style={{ marginTop: 0 }}>
        Removed for good: it can’t be undone. Nothing is changed in Salesforce. Admin and staff users and all settings stay. Registrations still
        waiting for approval stay too.
      </p>
      <label className="field" style={{ maxWidth: 260 }}>
        Type DELETE to confirm
        <input className="input" value={confirm} onChange={(e) => setConfirm(e.target.value)} autoComplete="off" disabled={!chosen} />
      </label>
      <div className="settings-actions" style={{ justifyContent: 'flex-start' }}>
        <button className="btn btn-danger" type="button" onClick={run} disabled={busy || !ready}>
          {busy ? 'Removing…' : 'Remove'}
        </button>
      </div>
      <MoreHelp title="Which data is “not in this org”?">
        A broker is listed when the app knows their Salesforce account ID but this org’s list of Channel Partner accounts doesn’t have it,
        typically accounts created while the app used the test sandbox. A project is listed when the app holds something for it (visibility,
        HODs, brokerage, photos or leads) but this org doesn’t show it in the app. Untick its box if the project only needs to be made visible
        in Salesforce again. Removing is refused if Salesforce can’t be reached or returns no brokers or projects at all.
      </MoreHelp>
    </>
  );
}

function ConfirmOrg({ onDone }: { onDone: (s: SalesforceStatus) => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const run = async () => {
    setBusy(true);
    setError(undefined);
    try {
      onDone(await settingsApi.confirmSalesforceOrg());
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      {error ? (
        <div className="alert alert-error" role="alert" style={{ margin: 0 }}>
          {error}
        </div>
      ) : null}
      <p className="field-help" style={{ marginTop: 0 }}>
        Nothing left over from another org. Record this org as the data’s own, so the page warns you if the credentials change again.
      </p>
      <div className="settings-actions" style={{ justifyContent: 'flex-start' }}>
        <button className="btn" type="button" onClick={run} disabled={busy}>
          {busy ? 'Saving…' : 'Confirm this org'}
        </button>
      </div>
    </>
  );
}

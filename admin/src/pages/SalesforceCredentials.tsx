import { useState } from 'react';
import { settingsApi } from '@/api/services';
import { Notice, type NoticeMessage } from '@/components/settings';
import { ErrorState, Loading } from '@/components/ui';
import { useAsync } from '@/hooks/useAsync';
import type { SalesforceCredentialSet, SalesforceCredentials, SalesforceCredentialsInput, SalesforceEnv } from '@/types';
import { formatDate } from '@/utils/format';

const LABEL: Record<SalesforceEnv, string> = { production: 'Production', sandbox: 'Sandbox (test)' };

/**
 * The Salesforce credentials of both orgs, entered here instead of the server's .env, and which one this server uses.
 * `onSwitched` reloads the connection details above once the server uses other credentials.
 */
export function SalesforceCredentialsSection({ onSwitched }: { onSwitched: () => void }) {
  const loaded = useAsync(() => settingsApi.getSalesforceCredentials());
  if (loaded.error && !loaded.data) return <ErrorState message={loaded.error} onRetry={loaded.reload} />;
  if (!loaded.data) return <Loading />;
  return <Credentials initial={loaded.data} onSwitched={onSwitched} />;
}

function Credentials({ initial, onSwitched }: { initial: SalesforceCredentials; onSwitched: () => void }) {
  const [creds, setCreds] = useState(initial);
  const [choice, setChoice] = useState<SalesforceEnv | ''>(initial.active ?? '');
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<NoticeMessage>();
  const [open, setOpen] = useState<SalesforceEnv | undefined>(initial.active ? undefined : 'production');

  const current = creds.active ?? '';
  const switchTo = async () => {
    const target = choice || null;
    const name = target ? LABEL[target] : 'the server’s .env file';
    if (!window.confirm(`Switch this server to ${name}? Brokers and projects then come from that Salesforce org.`)) return;
    setBusy(true);
    setNotice(undefined);
    try {
      setCreds(await settingsApi.useSalesforceCredentials(target));
      setNotice({ kind: 'success', text: `This server now uses ${name}.` });
      onSwitched();
    } catch (err) {
      setNotice({ kind: 'error', text: (err as Error).message });
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <h3 className="settings-group">Credentials</h3>
      <p className="field-help" style={{ marginTop: 0 }}>
        The Connected App details of each org. Secrets are stored encrypted and never shown again. The production server uses Production; the
        test server uses Sandbox.
      </p>
      <Notice notice={notice} />
      <div className="sf-use">
        <label className="field" style={{ maxWidth: 320, margin: 0 }}>
          This server uses
          <select className="select" value={choice} onChange={(e) => setChoice(e.target.value as SalesforceEnv | '')}>
            <option value="production" disabled={!creds.sets.production.saved}>
              {LABEL.production}
              {creds.sets.production.saved ? '' : ' (not saved yet)'}
            </option>
            <option value="sandbox" disabled={!creds.sets.sandbox.saved}>
              {LABEL.sandbox}
              {creds.sets.sandbox.saved ? '' : ' (not saved yet)'}
            </option>
            <option value="">The server’s .env file</option>
          </select>
        </label>
        <button className="btn btn-primary" type="button" onClick={switchTo} disabled={busy || choice === current}>
          {busy ? 'Switching…' : 'Switch'}
        </button>
      </div>
      <p className="field-help" style={{ marginTop: 0 }}>
        {creds.changedAt ? `Last changed ${formatDate(creds.changedAt)}${creds.changedBy ? ` by ${creds.changedBy}` : ''}. ` : ''}
        Switching checks the login first and applies to the next request, without a restart.
      </p>

      {(['production', 'sandbox'] as const).map((env) => (
        <details key={env} className="sf-set" open={open === env} onToggle={(e) => e.currentTarget.open && setOpen(env)}>
          <summary>
            {LABEL[env]}
            {creds.active === env ? <span className="pill pill-success">In use</span> : null}
            {creds.sets[env].saved ? null : <span className="pill pill-neutral">Not saved</span>}
            {creds.sets[env].secretsUnreadable ? <span className="pill pill-warning">Enter the secrets again</span> : null}
          </summary>
          <CredentialForm env={env} saved={creds.sets[env]} onSaved={(next) => (setCreds(next), creds.active === env && onSwitched())} />
        </details>
      ))}
    </>
  );
}

function CredentialForm({ env, saved, onSaved }: { env: SalesforceEnv; saved: SalesforceCredentialSet; onSaved: (c: SalesforceCredentials) => void }) {
  const blank = (): SalesforceCredentialsInput => ({
    loginUrl: saved.loginUrl,
    clientId: saved.clientId ?? '',
    clientSecret: '',
    webhookSecret: '',
    partnerRecordTypeId: saved.partnerRecordTypeId ?? '',
    partnerOwnerId: saved.partnerOwnerId ?? '',
  });
  const [form, setForm] = useState(blank);
  const [busy, setBusy] = useState<'save' | 'test'>();
  const [notice, setNotice] = useState<NoticeMessage>();

  const set = (key: keyof SalesforceCredentialsInput) => (e: React.ChangeEvent<HTMLInputElement>) => {
    setForm((f) => ({ ...f, [key]: e.target.value }));
    setNotice(undefined);
  };

  const run = async (what: 'save' | 'test') => {
    setBusy(what);
    setNotice(undefined);
    try {
      if (what === 'test') {
        const org = await settingsApi.testSalesforceCredentials(env, form);
        const text = `Logged in to ${org.sandbox ? 'a sandbox' : 'production'}: ${org.instanceUrl}${org.orgId ? ` (Org ID ${org.orgId})` : ''}.`;
        setNotice(org.warning ? { kind: 'error', text: `${text} ${org.warning}` } : { kind: 'success', text });
      } else {
        const next = await settingsApi.saveSalesforceCredentials(env, form);
        onSaved(next);
        setForm((f) => ({ ...f, clientSecret: '', webhookSecret: '' }));
        setNotice({ kind: 'success', text: 'Saved.' });
      }
    } catch (err) {
      setNotice({ kind: 'error', text: (err as Error).message });
    } finally {
      setBusy(undefined);
    }
  };

  const keep = 'Saved. Leave empty to keep it';
  return (
    <div className="settings-form" style={{ padding: '12px 0 4px' }}>
      <Notice notice={notice} />
      <label className="field">
        Login URL
        <input className="input" value={form.loginUrl} onChange={set('loginUrl')} placeholder={env === 'sandbox' ? 'https://test.salesforce.com' : 'https://login.salesforce.com'} />
      </label>
      <p className="field-help">
        {env === 'sandbox' ? 'https://test.salesforce.com' : 'https://login.salesforce.com'}, or the org’s own address (…my.salesforce.com).
      </p>
      <label className="field">
        Client ID (consumer key)
        <input className="input" value={form.clientId} onChange={set('clientId')} autoComplete="off" spellCheck={false} />
      </label>
      <label className="field">
        Client secret (consumer secret)
        <input
          className="input"
          type="password"
          value={form.clientSecret}
          onChange={set('clientSecret')}
          autoComplete="new-password"
          placeholder={saved.hasClientSecret && !saved.secretsUnreadable ? keep : ''}
        />
      </label>
      <label className="field">
        Webhook secret
        <input
          className="input"
          type="password"
          value={form.webhookSecret}
          onChange={set('webhookSecret')}
          autoComplete="new-password"
          placeholder={saved.hasWebhookSecret && !saved.secretsUnreadable ? keep : 'Optional: the server’s .env value is used'}
        />
      </label>
      <p className="field-help">What this org signs its calls to the app with (lead and partner updates).</p>
      <label className="field">
        Channel Partner record type ID
        <input className="input" value={form.partnerRecordTypeId} onChange={set('partnerRecordTypeId')} placeholder="Optional: looked up by name" />
      </label>
      <label className="field">
        Owner of new partner accounts (user ID)
        <input className="input" value={form.partnerOwnerId} onChange={set('partnerOwnerId')} placeholder="Optional: Salesforce’s default" />
      </label>
      <p className="field-help">IDs differ between orgs: use this org’s own, or leave them empty.</p>
      <div className="settings-actions">
        <button className="btn btn-primary" type="button" onClick={() => run('save')} disabled={!!busy}>
          {busy === 'save' ? 'Saving…' : 'Save'}
        </button>
        <button className="btn" type="button" onClick={() => run('test')} disabled={!!busy}>
          {busy === 'test' ? 'Checking…' : 'Test login'}
        </button>
      </div>
      {saved.updatedAt ? (
        <p className="settings-meta">
          Saved {formatDate(saved.updatedAt)}
          {saved.updatedBy ? ` by ${saved.updatedBy}` : ''}
        </p>
      ) : null}
    </div>
  );
}

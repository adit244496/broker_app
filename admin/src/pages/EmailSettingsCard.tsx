import { useEffect, useState, type FormEvent } from 'react';
import { settingsApi } from '@/api/services';
import { useAuth } from '@/auth';
import { Notice, SettingsSection, type NoticeMessage, type SectionStatus } from '@/components/settings';
import { ErrorState, Loading } from '@/components/ui';
import { useAsync } from '@/hooks/useAsync';
import type { EmailProvider, EmailSettings, SmtpSecurity, TestEmailKind } from '@/types';
import { formatDate } from '@/utils/format';

const TITLE = 'Email';
const DESCRIPTION = 'The mailbox that sends login codes, approval requests and other emails from the app.';

const PROVIDERS: { value: EmailProvider; label: string; help: string }[] = [
  {
    value: 'google',
    label: 'Gmail / Google Workspace',
    help: 'Turn on 2-Step Verification for the account, then create an app password at myaccount.google.com/apppasswords.',
  },
  {
    value: 'microsoft',
    label: 'Outlook / Microsoft 365',
    help: 'Create an app password in the account’s security settings. For Microsoft 365, your IT admin must allow SMTP AUTH for this mailbox.',
  },
  { value: 'other', label: 'Other mail server', help: 'Enter the SMTP server details from your email provider.' },
];

const TEST_KINDS: { value: TestEmailKind; label: string; help: string }[] = [
  { value: 'simple', label: 'Simple test', help: 'A short message, to check that this account can send.' },
  { value: 'registration', label: 'New broker registration', help: 'A sample with a document attached and Approve / Deny buttons.' },
  { value: 'lead', label: 'New lead', help: 'A sample with Approve / Reject buttons.' },
  { value: 'booked', label: 'Lead booked', help: 'A sample for information only, without buttons.' },
  { value: 'claim', label: 'Brokerage claim', help: 'A sample with a bill attached and Approve / Reject buttons.' },
];

function statusOf(s: EmailSettings): SectionStatus {
  if (s.passwordUnreadable) return { label: 'Needs attention', tone: 'warning' };
  return s.source === 'none' ? { label: 'Not set up', tone: 'warning' } : { label: 'Active', tone: 'success' };
}

interface Props {
  onStatus: (s: SectionStatus) => void;
  /** Whether emails can be sent: approval emails depend on it. */
  onReady: (ready: boolean) => void;
}

/** The SMTP account emails are sent from. */
export function EmailSettingsCard(props: Props) {
  const settings = useAsync(() => settingsApi.getEmail());
  if (settings.data) return <EmailForm initial={settings.data} {...props} />;
  return (
    <SettingsSection title={TITLE} description={DESCRIPTION}>
      {settings.error ? <ErrorState message={settings.error} onRetry={settings.reload} /> : <Loading />}
    </SettingsSection>
  );
}

function EmailForm({ initial, onStatus, onReady }: Props & { initial: EmailSettings }) {
  const { user } = useAuth();
  const [current, setCurrent] = useState(initial);
  const [provider, setProvider] = useState<EmailProvider>(initial.provider ?? 'google');
  const [email, setEmail] = useState(initial.email ?? '');
  const [appPassword, setAppPassword] = useState('');
  const [fromName, setFromName] = useState(initial.fromName ?? 'AmbujaNeotia Partner360');
  const [host, setHost] = useState(initial.provider === 'other' ? initial.host ?? '' : '');
  const [port, setPort] = useState(String(initial.provider === 'other' ? initial.port ?? 587 : 587));
  const [security, setSecurity] = useState<SmtpSecurity>(initial.provider === 'other' ? initial.security ?? 'starttls' : 'starttls');
  const [testTo, setTestTo] = useState('');
  const [testKind, setTestKind] = useState<TestEmailKind>('simple');
  const [testNotice, setTestNotice] = useState<NoticeMessage>();
  const [busy, setBusy] = useState<'save' | 'test'>();
  const [notice, setNotice] = useState<NoticeMessage>();

  /** Wraps a field setter so editing clears the last save/test message. */
  const edit =
    <T,>(set: (v: T) => void) =>
    (v: T) => {
      set(v);
      setNotice(undefined);
    };

  useEffect(() => {
    onStatus(statusOf(current));
    onReady(current.configured);
  }, [current, onStatus, onReady]);

  const needsPassword = !current.hasPassword || current.passwordUnreadable;
  const help = PROVIDERS.find((p) => p.value === provider)!.help;

  const save = async (e: FormEvent) => {
    e.preventDefault();
    setBusy('save');
    setNotice(undefined);
    try {
      const saved = await settingsApi.saveEmail({
        provider,
        email: email.trim(),
        appPassword: appPassword.trim() || undefined,
        fromName: fromName.trim(),
        ...(provider === 'other' ? { host: host.trim(), port: Number(port) || 587, security } : {}),
      });
      setCurrent(saved);
      setAppPassword('');
      setNotice({ kind: 'success', text: 'Saved. Send a test email to check it works.' });
    } catch (err) {
      setNotice({ kind: 'error', text: (err as Error).message });
    } finally {
      setBusy(undefined);
    }
  };

  const sendTest = async () => {
    setBusy('test');
    setTestNotice(undefined);
    try {
      const res = await settingsApi.testEmail(testKind, testTo.trim() || undefined);
      setTestNotice({ kind: 'success', text: `Test email sent to ${res.to}. Check its inbox (and spam folder).` });
    } catch (err) {
      setTestNotice({ kind: 'error', text: (err as Error).message });
    } finally {
      setBusy(undefined);
    }
  };

  return (
    <SettingsSection title={TITLE} description={DESCRIPTION} status={statusOf(current)} meta={savedNote(current)}>
      <form className="settings-form" onSubmit={save} noValidate>
        <Notice notice={notice} />
        {current.passwordUnreadable ? (
          <div className="alert alert-warning" role="status" style={{ margin: 0 }}>
            The saved app password can no longer be read (the server’s secret key changed). Enter it again.
          </div>
        ) : null}

        <label className="field">
          Email provider
          <select className="select" value={provider} onChange={(e) => edit(setProvider)(e.target.value as EmailProvider)}>
            {PROVIDERS.map((p) => (
              <option key={p.value} value={p.value}>
                {p.label}
              </option>
            ))}
          </select>
        </label>
        <p className="field-help">{help}</p>

        <div className="settings-row">
          <label className="field">
            Email address
            <input
              className="input"
              type="email"
              autoComplete="off"
              placeholder="noreply@ambujaneotia.com"
              value={email}
              onChange={(e) => edit(setEmail)(e.target.value)}
              required
            />
          </label>
          <label className="field">
            App password
            <input
              className="input"
              type="password"
              autoComplete="new-password"
              placeholder={needsPassword ? '16-character app password' : 'Saved · leave empty to keep it'}
              value={appPassword}
              onChange={(e) => edit(setAppPassword)(e.target.value)}
            />
          </label>
        </div>

        <label className="field">
          Sender name
          <input className="input" value={fromName} onChange={(e) => edit(setFromName)(e.target.value)} maxLength={100} />
        </label>

        {provider === 'other' ? (
          <div className="settings-row settings-row-3">
            <label className="field">
              SMTP server
              <input className="input" placeholder="smtp.example.com" value={host} onChange={(e) => edit(setHost)(e.target.value)} />
            </label>
            <label className="field">
              Port
              <input className="input" inputMode="numeric" value={port} onChange={(e) => edit(setPort)(e.target.value.replace(/\D/g, ''))} />
            </label>
            <label className="field">
              Security
              <select className="select" value={security} onChange={(e) => edit(setSecurity)(e.target.value as SmtpSecurity)}>
                <option value="starttls">STARTTLS (usually 587)</option>
                <option value="ssl">SSL/TLS (usually 465)</option>
                <option value="none">None</option>
              </select>
            </label>
          </div>
        ) : null}

        <div className="settings-actions">
          <button
            className="btn btn-primary"
            type="submit"
            disabled={!!busy || !email.trim() || (needsPassword && !appPassword.trim())}
          >
            {busy === 'save' ? 'Saving…' : 'Save'}
          </button>
        </div>
      </form>

      <div className="settings-test">
        <h3>Send a test email</h3>
        {current.configured ? (
          <>
            <Notice notice={testNotice} />
            <div className="toolbar" style={{ marginBottom: 0 }}>
              <select className="select" aria-label="Which email" value={testKind} onChange={(e) => setTestKind(e.target.value as TestEmailKind)}>
                {TEST_KINDS.map((k) => (
                  <option key={k.value} value={k.value}>
                    {k.label}
                  </option>
                ))}
              </select>
              <input
                className="input grow"
                type="email"
                placeholder={user?.email ?? 'Recipient'}
                aria-label="Test recipient"
                value={testTo}
                onChange={(e) => setTestTo(e.target.value)}
              />
              <button className="btn btn-secondary" type="button" onClick={sendTest} disabled={!!busy}>
                {busy === 'test' ? 'Sending…' : 'Send test email'}
              </button>
            </div>
            <p className="field-help">
              {TEST_KINDS.find((k) => k.value === testKind)!.help}
              {testKind === 'simple' ? '' : ' The details are made up, it’s marked [TEST], and it only goes to this address.'} Uses the saved account, not unsaved changes above.
            </p>
          </>
        ) : (
          <p className="field-help">Save an email account above first.</p>
        )}
      </div>
    </SettingsSection>
  );
}

function savedNote(s: EmailSettings) {
  if (s.source === 'admin') return `Saved${s.updatedBy ? ` by ${s.updatedBy}` : ''}${s.updatedAt ? ` on ${formatDate(s.updatedAt)}` : ''}`;
  if (s.source === 'env') return 'Using the server’s own settings. Save an account here to replace them.';
  return 'Until this is set up, emails are only written to the server log.';
}

import { useEffect, useState, type FormEvent, type ReactNode } from 'react';
import { settingsApi } from '@/api/services';
import { MoreHelp, Notice, SettingsSection, StatusPill, type NoticeMessage, type SectionStatus } from '@/components/settings';
import { ErrorState, Loading } from '@/components/ui';
import { useAsync } from '@/hooks/useAsync';
import type { SmsMessage, SmsProvider, SmsSettings } from '@/types';
import { formatDate, formatTime } from '@/utils/format';

const TITLE = 'SMS';
const DESCRIPTION = 'The SMS account that sends brokers their login code. It’s used unless WhatsApp is switched on.';
const NAMES: Record<SmsProvider, string> = { smscannon: 'SMSCannon', gupshup: 'Gupshup' };
const CODE = '{code}';
const DLT_VAR = '{#var#}';

function statusOf(s: SmsSettings): SectionStatus {
  if (s.passwordUnreadable) return { label: 'Needs attention', tone: 'warning' };
  return s.source === 'none' ? { label: 'Not set up', tone: 'warning' } : { label: 'Active', tone: 'success' };
}

/** The SMS account (SMSCannon or Gupshup, and the DLT registration) broker login codes are sent from. */
export function SmsSettingsCard({ onStatus }: { onStatus: (s: SectionStatus) => void }) {
  const settings = useAsync(() => settingsApi.getSms());
  if (settings.data) return <SmsForm initial={settings.data} onStatus={onStatus} />;
  return (
    <SettingsSection title={TITLE} description={DESCRIPTION}>
      {settings.error ? <ErrorState message={settings.error} onRetry={settings.reload} /> : <Loading />}
    </SettingsSection>
  );
}

function SmsForm({ initial, onStatus }: { initial: SmsSettings; onStatus: (s: SectionStatus) => void }) {
  const [current, setCurrent] = useState(initial);
  const [provider, setProvider] = useState<SmsProvider>(initial.provider ?? (initial.source === 'admin' ? 'gupshup' : 'smscannon'));
  const [userid, setUserid] = useState(initial.userid ?? '');
  const [password, setPassword] = useState('');
  const [apiKey, setApiKey] = useState('');
  const [senderId, setSenderId] = useState(initial.senderId ?? '');
  const [entityId, setEntityId] = useState(initial.entityId ?? '');
  const [templateId, setTemplateId] = useState(initial.templateId ?? '');
  // Shown the way the DLT portal shows it, so admins can compare it word for word.
  const [template, setTemplate] = useState(initial.template.replace(CODE, DLT_VAR));
  const messages = useAsync(() => settingsApi.listSmsMessages());
  const [testMobile, setTestMobile] = useState('');
  const [busy, setBusy] = useState<'save' | 'test'>();
  const [notice, setNotice] = useState<NoticeMessage>();

  /** Wraps a field setter so editing clears the last save/test message. */
  const edit =
    <T,>(set: (v: T) => void) =>
    (v: T) => {
      set(v);
      setNotice(undefined);
    };

  useEffect(() => onStatus(statusOf(current)), [current, onStatus]);

  const cannon = provider === 'smscannon';
  const name = NAMES[provider];
  // A saved secret only counts while it's readable and the saved account is this provider's.
  const savedAs = current.source === 'admin' ? (current.provider ?? 'gupshup') : undefined;
  const unreadable = !!current.passwordUnreadable && savedAs === provider;
  const needsPassword = !current.hasPassword || unreadable;
  const needsApiKey = !current.hasApiKey || unreadable;
  const placeholders = template.split(DLT_VAR).length - 1 + template.split(CODE).length - 1;
  const complete = cannon
    ? senderId.trim().length === 6 && !!templateId.trim() && placeholders === 1 && (!needsApiKey || !!apiKey.trim())
    : !!userid.trim() && (!senderId.trim() || senderId.trim().length === 6) && placeholders === 1 && (!needsPassword || !!password.trim());

  const save = async (e: FormEvent) => {
    e.preventDefault();
    setBusy('save');
    setNotice(undefined);
    try {
      const saved = await settingsApi.saveSms({
        provider,
        userid: cannon ? '' : userid.trim(),
        password: cannon ? undefined : password.trim() || undefined,
        apiKey: cannon ? apiKey.trim() || undefined : undefined,
        senderId: senderId.trim(),
        entityId: entityId.trim(),
        templateId: templateId.trim(),
        template: template.trim(),
      });
      setCurrent(saved);
      setSenderId(saved.senderId ?? senderId);
      setTemplate(saved.template.replace(CODE, DLT_VAR));
      setPassword('');
      setApiKey('');
      setNotice({ kind: 'success', text: `Saved. Login codes now go by SMS through ${name}. Send a test SMS to check it works.` });
    } catch (err) {
      setNotice({ kind: 'error', text: (err as Error).message });
    } finally {
      setBusy(undefined);
    }
  };

  const sendTest = async () => {
    setBusy('test');
    setNotice(undefined);
    try {
      const res = await settingsApi.testSms(testMobile.trim());
      const by = NAMES[res.provider ?? 'gupshup'];
      const reply = res.reply ? ` ${by} replied: ${res.reply}` : '';
      setNotice({ kind: 'success', text: `${by} accepted the test SMS to ${res.to} (code ${res.code}). Check the phone.${reply}` });
    } catch (err) {
      setNotice({ kind: 'error', text: (err as Error).message });
    } finally {
      setBusy(undefined);
      messages.reload();
    }
  };

  return (
    <SettingsSection title={TITLE} description={DESCRIPTION} status={statusOf(current)} meta={savedNote(current)}>
      <form className="settings-form" onSubmit={save} noValidate>
        <fieldset className="choice-group">
          <legend>Which company sends the SMS?</legend>
          {(
            [
              ['smscannon', 'SMSCannon', 'Signs in with an API key from the SMSCannon panel.'],
              ['gupshup', 'Gupshup', 'Enterprise SMS account with a user ID (usually starts with 2000) and password.'],
            ] as const
          ).map(([value, label, help]) => (
            <label key={value} className={`choice ${provider === value ? 'checked' : ''}`}>
              <input type="radio" name="sms-provider" checked={provider === value} onChange={() => edit(setProvider)(value)} />
              <span>
                <strong>
                  {label}
                  {savedAs === value ? ' · in use' : ''}
                </strong>
                <span className="choice-help">{help}</span>
              </span>
            </label>
          ))}
        </fieldset>
        <MoreHelp title="Where do I find these details?">
          {cannon ? (
            <>
              The API key is in the SMSCannon panel (sign in at smscannon.com). The sender ID, template ID and template text are from the
              company’s DLT registration; SMSCannon needs the sender ID and template ID with every message.
            </>
          ) : (
            <>
              The user ID and password are from the Gupshup <strong>Enterprise SMS</strong> account. The sender ID, entity ID, template ID
              and template text are from the company’s DLT registration. If Gupshup already keeps the sender ID or the DLT IDs with your
              account, you can leave those empty here.
            </>
          )}
        </MoreHelp>
        <Notice notice={notice} />
        {unreadable ? (
          <div className="alert alert-warning" role="status" style={{ margin: 0 }}>
            The saved {cannon ? 'SMSCannon API key' : 'Gupshup password'} can no longer be read (the server’s secret key changed). Enter
            it again.
          </div>
        ) : null}

        {cannon ? (
          <>
            <h3 className="settings-group">SMSCannon account</h3>
            <label className="field">
              API key
              <input
                className="input"
                type="password"
                autoComplete="new-password"
                placeholder={needsApiKey ? 'From the SMSCannon panel' : 'Saved · leave empty to keep it'}
                value={apiKey}
                onChange={(e) => edit(setApiKey)(e.target.value)}
              />
            </label>
          </>
        ) : (
          <>
        <h3 className="settings-group">Gupshup account</h3>
        <div className="settings-row">
          <label className="field">
            Gupshup user ID
            <input
              className="input"
              inputMode="numeric"
              autoComplete="off"
              placeholder="2000123456"
              value={userid}
              onChange={(e) => edit(setUserid)(e.target.value.replace(/\D/g, ''))}
            />
          </label>
          <label className="field">
            Gupshup password
            <input
              className="input"
              type="password"
              autoComplete="new-password"
              placeholder={needsPassword ? 'Account password' : 'Saved · leave empty to keep it'}
              value={password}
              onChange={(e) => edit(setPassword)(e.target.value)}
            />
          </label>
        </div>
          </>
        )}

        <h3 className="settings-group">DLT registration</h3>
        <div className="settings-row settings-row-ids">
          <label className="field">
            Sender ID{cannon ? '' : ' (optional)'}
            <input
              className="input"
              autoComplete="off"
              placeholder="AMBNEO"
              maxLength={6}
              value={senderId}
              onChange={(e) => edit(setSenderId)(e.target.value.replace(/[^a-z]/gi, '').toUpperCase())}
            />
          </label>
          {!cannon ? (
            <label className="field">
              DLT entity ID (optional)
              <input
                className="input"
                inputMode="numeric"
                autoComplete="off"
                value={entityId}
                onChange={(e) => edit(setEntityId)(e.target.value.replace(/\D/g, ''))}
              />
            </label>
          ) : null}
          <label className="field">
            DLT template ID{cannon ? '' : ' (optional)'}
            <input
              className="input"
              inputMode="numeric"
              autoComplete="off"
              value={templateId}
              onChange={(e) => edit(setTemplateId)(e.target.value.replace(/\D/g, ''))}
            />
          </label>
        </div>

        <label className="field">
          Approved OTP template text
          <textarea
            className="input"
            maxLength={500}
            value={template}
            onChange={(e) => edit(setTemplate)(e.target.value)}
          />
        </label>
        <p className="field-help">
          Paste it exactly as approved on the DLT portal, with {DLT_VAR} where the code goes. If anything differs, operators block
          the SMS.
          {placeholders !== 1 ? <strong> The template must contain {DLT_VAR} exactly once.</strong> : null}
        </p>

        <div className="settings-actions">
          <button className="btn btn-primary" type="submit" disabled={!!busy || !complete}>
            {busy === 'save' ? 'Saving…' : 'Save'}
          </button>
        </div>
      </form>

      {current.source === 'admin' && (current.ready ?? (current.hasPassword && !current.passwordUnreadable)) && savedAs === provider ? (
        <div className="settings-test">
          <h3>Send a test SMS</h3>
          <div className="toolbar" style={{ marginBottom: 0 }}>
            <input
              className="input grow"
              type="tel"
              inputMode="numeric"
              placeholder="10-digit mobile number"
              aria-label="Test mobile number"
              value={testMobile}
              onChange={(e) => setTestMobile(e.target.value)}
            />
            <button
              className="btn btn-secondary"
              type="button"
              onClick={sendTest}
              disabled={!!busy || testMobile.replace(/\D/g, '').length < 10}
            >
              {busy === 'test' ? 'Sending…' : 'Send test SMS'}
            </button>
          </div>
        </div>
      ) : null}
      {cannon ? (
        <Delivery messages={messages.data} error={messages.error} onRefresh={messages.reload}>
          SMSCannon accepting an SMS doesn’t mean it arrives. Its delivery reports aren’t connected yet: check the delivery report in the
          SMSCannon panel.
        </Delivery>
      ) : (
        <Delivery url={current.deliveryReportUrl} messages={messages.data} error={messages.error} onRefresh={messages.reload}>
          Gupshup accepting an SMS doesn’t mean it arrives. To see the result here, sign in at enterprise.smsgupshup.com, open Settings → Advanced
          Account Settings, and save this address as the <strong>Realtime Delivery URL</strong>. Keep it private.
        </Delivery>
      )}
    </SettingsSection>
  );
}

function savedNote(s: SmsSettings) {
  if (s.source === 'admin') return `Saved${s.updatedBy ? ` by ${s.updatedBy}` : ''}${s.updatedAt ? ` on ${formatDate(s.updatedAt)}` : ''}`;
  if (s.source === 'env') return 'Using the server’s own settings. Save an account here to replace them.';
  return undefined;
}

const STATUS: Record<SmsMessage['status'], SectionStatus> = {
  delivered: { label: 'Delivered', tone: 'success' },
  accepted: { label: 'Sent, no report yet', tone: 'neutral' },
  sent: { label: 'Sent', tone: 'neutral' },
  read: { label: 'Read', tone: 'success' },
  unknown: { label: 'Unknown', tone: 'neutral' },
  failed: { label: 'Not delivered', tone: 'warning' },
  refused: { label: 'Refused', tone: 'warning' },
};

/** Whether the latest messages arrived, and (children) how to get Gupshup to tell us. */
export function Delivery({
  url,
  messages,
  error,
  onRefresh,
  noun = 'SMS',
  children,
}: {
  url?: string;
  messages?: SmsMessage[];
  error?: string;
  onRefresh: () => void;
  noun?: string;
  children: ReactNode;
}) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(url ?? '');
      setCopied(true);
    } catch {
      // Not allowed here: the address can be selected by hand.
    }
  };
  return (
    <div className="settings-test">
      <h3>Delivery status</h3>
      <p className="field-help">{children}</p>
      <div className="toolbar">
        {url ? (
          <>
            <input className="input grow" readOnly value={url} aria-label="Delivery report address" onFocus={(e) => e.target.select()} />
            <button type="button" className="btn btn-secondary" onClick={copy}>
              {copied ? 'Copied' : 'Copy'}
            </button>
          </>
        ) : null}
        <button type="button" className="btn btn-ghost" onClick={onRefresh}>
          Refresh
        </button>
      </div>
      {error && !messages ? <ErrorState message={error} onRetry={onRefresh} /> : null}
      {messages?.length ? (
        <ul className="people">
          {messages.map((m) => (
            <li key={m.id}>
              <div className="people-row">
                <div className="people-name">
                  <strong>{m.to}</strong>
                  <small>
                    {m.purpose === 'test' ? 'Test' : 'Login code'} · {formatDate(m.sentAt)}, {formatTime(m.sentAt)}
                  </small>
                  {m.detail ? <small>{m.detail}</small> : null}
                </div>
                <StatusPill status={STATUS[m.status]} />
              </div>
            </li>
          ))}
        </ul>
      ) : messages ? (
        <p className="settings-empty">No {noun} sent in the last 30 days.</p>
      ) : null}
    </div>
  );
}

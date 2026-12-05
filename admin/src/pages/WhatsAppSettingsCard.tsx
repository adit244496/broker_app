import { useEffect, useState, type FormEvent } from 'react';
import { settingsApi } from '@/api/services';
import { MoreHelp, Notice, SettingsSection, type NoticeMessage, type SectionStatus } from '@/components/settings';
import { ErrorState, Loading } from '@/components/ui';
import { useAsync } from '@/hooks/useAsync';
import type { WhatsAppMethod, WhatsAppSettings } from '@/types';
import { formatDate } from '@/utils/format';
import { Delivery } from './SmsSettingsCard';

const TITLE = 'WhatsApp';
const DESCRIPTION = 'Send brokers their login code on WhatsApp instead of SMS, through Gupshup. Email codes are not affected.';

const CODE = '{code}';
// How the Gupshup console shows the template's variable.
const WA_VAR = '{{1}}';

function statusOf(s: WhatsAppSettings): SectionStatus {
  if (s.apiKeyUnreadable) return { label: 'Needs attention', tone: 'warning' };
  return s.active ? { label: 'On', tone: 'success' } : { label: 'Off', tone: 'neutral' };
}

/** The Gupshup WhatsApp account broker login codes can be sent from, instead of SMS. */
export function WhatsAppSettingsCard({ onStatus }: { onStatus: (s: SectionStatus) => void }) {
  const settings = useAsync(() => settingsApi.getWhatsapp());
  if (settings.data) return <WhatsAppForm initial={settings.data} onStatus={onStatus} />;
  return (
    <SettingsSection title={TITLE} description={DESCRIPTION}>
      {settings.error ? <ErrorState message={settings.error} onRetry={settings.reload} /> : <Loading />}
    </SettingsSection>
  );
}

function WhatsAppForm({ initial, onStatus }: { initial: WhatsAppSettings; onStatus: (s: SectionStatus) => void }) {
  const [current, setCurrent] = useState(initial);
  const [method, setMethod] = useState<WhatsAppMethod>(initial.method);
  const [userid, setUserid] = useState(initial.userid ?? '');
  const [password, setPassword] = useState('');
  const [body, setBody] = useState(initial.body.replace(CODE, WA_VAR));
  const [footer, setFooter] = useState(initial.footer);
  const [autoOptIn, setAutoOptIn] = useState(initial.autoOptIn);
  const [apiKey, setApiKey] = useState('');
  const messages = useAsync(() => settingsApi.listWhatsappMessages());
  const [source, setSource] = useState(initial.source ?? '');
  const [appName, setAppName] = useState(initial.appName ?? '');
  const [templateId, setTemplateId] = useState(initial.templateId ?? '');
  const [codeInButton, setCodeInButton] = useState(initial.codeInButton);
  const [enabled, setEnabled] = useState(initial.enabled);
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

  // A secret has to be entered when none is saved for this kind of account, it can't be read, or the account changed.
  const unreadable = !!current.apiKeyUnreadable && current.method === method;
  const needsKey = !current.hasApiKey || unreadable;
  const needsPassword = !current.hasPassword || unreadable || userid.trim() !== current.userid;
  const placeholders = body.split(WA_VAR).length - 1 + body.split(CODE).length - 1;
  const complete =
    method === 'password'
      ? !!userid.trim() && placeholders === 1 && (!needsPassword || !!password.trim())
      : source.replace(/\D/g, '').length >= 10 && !!appName.trim() && !!templateId.trim() && (!needsKey || !!apiKey.trim());

  const save = async (e: FormEvent) => {
    e.preventDefault();
    setBusy('save');
    setNotice(undefined);
    try {
      const saved = await settingsApi.saveWhatsapp({
        method,
        userid: userid.trim(),
        password: password.trim() || undefined,
        body: body.trim(),
        footer: footer.trim(),
        autoOptIn,
        apiKey: apiKey.trim() || undefined,
        source: source.trim(),
        appName: appName.trim(),
        templateId: templateId.trim(),
        codeInButton,
        enabled,
      });
      setCurrent(saved);
      setSource(saved.source ?? source);
      setApiKey('');
      setPassword('');
      setBody(saved.body.replace(CODE, WA_VAR));
      setNotice({
        kind: 'success',
        text: saved.active
          ? 'Saved. Mobile login codes now go by WhatsApp. Send a test message to check it works.'
          : 'Saved. Login codes still go by SMS until you switch WhatsApp on. Send a test message first.',
      });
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
      const res = await settingsApi.testWhatsapp(testMobile.trim());
      setNotice({
        kind: 'success',
        text: `Sent to ${res.to} with the code ${res.code}. Gupshup accepted it; check the phone to confirm it arrived.`,
      });
      messages.reload();
    } catch (err) {
      setNotice({ kind: 'error', text: (err as Error).message });
    } finally {
      setBusy(undefined);
    }
  };

  return (
    <SettingsSection title={TITLE} description={DESCRIPTION} status={statusOf(current)} meta={savedNote(current)}>
      <form className="settings-form" onSubmit={save} noValidate>
        <fieldset className="choice-group">
          <legend>How does your Gupshup WhatsApp account sign in?</legend>
          {(
            [
              ['password', 'User ID and password', 'Enterprise accounts. Gupshup gives you the user ID (usually starts with 2000) and password.'],
              ['api_key', 'API key', 'Accounts that have an API key in the Gupshup console.'],
            ] as const
          ).map(([value, label, help]) => (
            <label key={value} className={`choice ${method === value ? 'checked' : ''}`}>
              <input type="radio" name="wa-method" checked={method === value} onChange={() => edit(setMethod)(value)} />
              <span>
                <strong>{label}</strong>
                <span className="choice-help">{help}</span>
              </span>
            </label>
          ))}
        </fieldset>
        <MoreHelp title="Where do I find these details?">
          {method === 'password' ? (
            <>
              Ask Gupshup for the <strong>WhatsApp</strong> account’s user ID and password. It isn’t the SMS account: each channel has its own. The template
              text is in the Gupshup console; it must be in Meta’s <strong>Authentication</strong> category and approved.
            </>
          ) : (
            <>
              In the Gupshup console (Conversation Cloud), starting from <strong>Channels → WhatsApp</strong>. The template must be in Meta’s{' '}
              <strong>Authentication</strong> category, approved, with one variable for the code. If you can’t see the API key, ask the owner of the Gupshup
              account.
            </>
          )}
        </MoreHelp>
        <Notice notice={notice} />
        {unreadable ? (
          <div className="alert alert-warning" role="status" style={{ margin: 0 }}>
            The saved {method === 'password' ? 'password' : 'API key'} can no longer be read (the server’s secret key changed). Enter it again.
          </div>
        ) : null}

        {method === 'password' ? (
          <>
            <div className="settings-row">
              <label className="field">
                WhatsApp account user ID
                <input
                  className="input"
                  inputMode="numeric"
                  autoComplete="off"
                  placeholder="2000…"
                  value={userid}
                  onChange={(e) => edit(setUserid)(e.target.value.replace(/\D/g, ''))}
                />
              </label>
              <label className="field">
                WhatsApp account password
                <input
                  className="input"
                  type="password"
                  autoComplete="new-password"
                  placeholder={needsPassword ? 'From Gupshup' : 'Saved · leave empty to keep it'}
                  value={password}
                  onChange={(e) => edit(setPassword)(e.target.value)}
                />
              </label>
            </div>
            <label className="field">
              Approved template text
              <textarea className="input" maxLength={1024} value={body} onChange={(e) => edit(setBody)(e.target.value)} />
            </label>
            <p className="field-help">
              Copy it exactly from the Gupshup console, with {WA_VAR} where the code goes and any * signs. If anything differs, Gupshup refuses the message.
              {placeholders !== 1 ? <strong> The text must contain {WA_VAR} exactly once.</strong> : null}
            </p>
            <label className="field">
              Footer (only if the template has one)
              <input
                className="input"
                maxLength={60}
                placeholder="This code expires in 5 minutes."
                value={footer}
                onChange={(e) => edit(setFooter)(e.target.value)}
              />
            </label>
          </>
        ) : (
          <>
            <div className="settings-row">
              <label className="field">
                Gupshup API key
                <input
                  className="input"
                  type="password"
                  autoComplete="new-password"
                  placeholder={needsKey ? 'From the Gupshup console' : 'Saved · leave empty to keep it'}
                  value={apiKey}
                  onChange={(e) => edit(setApiKey)(e.target.value)}
                />
              </label>
              <label className="field">
                Gupshup app name
                <input
                  className="input"
                  autoComplete="off"
                  placeholder="As shown in the Gupshup console"
                  value={appName}
                  onChange={(e) => edit(setAppName)(e.target.value)}
                />
              </label>
            </div>

            <div className="settings-row">
              <label className="field">
                WhatsApp business number
                <input
                  className="input"
                  inputMode="numeric"
                  autoComplete="off"
                  placeholder="916292224947"
                  value={source}
                  onChange={(e) => edit(setSource)(e.target.value.replace(/[^\d+ ]/g, ''))}
                />
              </label>
              <label className="field">
                Authentication template ID
                <input
                  className="input"
                  autoComplete="off"
                  placeholder="Template ID from Gupshup"
                  value={templateId}
                  onChange={(e) => edit(setTemplateId)(e.target.value)}
                />
              </label>
            </div>
            <p className="field-help">Enter the number with its country code (91…).</p>
          </>
        )}

        <label className="settings-check">
          <input type="checkbox" checked={codeInButton} onChange={(e) => edit(setCodeInButton)(e.target.checked)} />
          <span>
            <span>
              The template has a <strong>Copy code</strong> button
            </span>
            <small>Meta’s standard Authentication template has one. Untick only if yours has no button.</small>
          </span>
        </label>
        {method === 'password' ? (
          <label className="settings-check">
            <input type="checkbox" checked={autoOptIn} onChange={(e) => edit(setAutoOptIn)(e.target.checked)} />
            <span>
              <span>Opt brokers in when they ask for a code</span>
              <small>
                Gupshup only delivers to numbers that have opted in. With this on, a broker’s number is marked as opted in to WhatsApp messages from the
                company when they request a login code. Tick it only if your brokers have agreed to that.
              </small>
            </span>
          </label>
        ) : null}
        <label className="settings-check settings-switch">
          <input type="checkbox" checked={enabled} onChange={(e) => edit(setEnabled)(e.target.checked)} />
          <span>
            <span>Send mobile login codes on WhatsApp</span>
            <small>Takes effect when you save. You can save and send a test message before switching this on.</small>
          </span>
        </label>

        <div className="settings-actions">
          <button className="btn btn-primary" type="submit" disabled={!!busy || !complete}>
            {busy === 'save' ? 'Saving…' : 'Save'}
          </button>
        </div>
      </form>

      {(current.method === 'password' ? current.hasPassword : current.hasApiKey) && !current.apiKeyUnreadable ? (
        <div className="settings-test">
          <h3>Send a test message</h3>
          <div className="toolbar" style={{ marginBottom: 0 }}>
            <input
              className="input grow"
              type="tel"
              inputMode="numeric"
              placeholder="10-digit mobile number with WhatsApp"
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
              {busy === 'test' ? 'Sending…' : 'Send test message'}
            </button>
          </div>
        </div>
      ) : null}
      {current.hasApiKey || current.hasPassword ? (
        <Delivery url={current.deliveryReportUrl} messages={messages.data} error={messages.error} onRefresh={messages.reload} noun="WhatsApp messages">
          Gupshup accepting a message doesn’t mean it arrives. To see sent, delivered, read or failed here, open your app in the Gupshup console, go to{' '}
          <strong>Integration → Webhooks</strong>, create a webhook for <strong>Campaign Manager and API → Delivery events</strong>, and save this address as
          its callback URL. Gupshup keeps only one delivery address, so this replaces any other. Keep it private.
        </Delivery>
      ) : null}
    </SettingsSection>
  );
}

function savedNote(s: WhatsAppSettings) {
  const saved = `Saved${s.updatedBy ? ` by ${s.updatedBy}` : ''}${s.updatedAt ? ` on ${formatDate(s.updatedAt)}` : ''}`;
  return `Mobile login codes now go by ${s.active ? 'WhatsApp' : 'SMS'}.${s.hasApiKey ? ` ${saved}.` : ''}`;
}

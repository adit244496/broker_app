import { useEffect, useState } from 'react';
import { settingsApi } from '@/api/services';
import { forgetAccountForm } from '@/components/AccountDetails';
import { FieldListEditor, FormSaveBar } from '@/components/FieldListEditor';
import { MoreHelp, SettingsSection, type NoticeMessage, type SectionStatus } from '@/components/settings';
import { ErrorState, Loading } from '@/components/ui';
import { useAsync } from '@/hooks/useAsync';
import type { AccountField, AccountFieldType, AccountSection } from '@/types';

const TYPES: { value: AccountFieldType; label: string }[] = [
  { value: 'text', label: 'Text' },
  { value: 'textarea', label: 'Long text' },
  { value: 'mobile', label: 'Mobile (10 digits)' },
  { value: 'tel', label: 'Phone / landline' },
  { value: 'email', label: 'Email' },
  { value: 'number', label: 'Number' },
  { value: 'picklist', label: 'Dropdown' },
  { value: 'url', label: 'Website' },
  { value: 'pan', label: 'PAN' },
  { value: 'gstin', label: 'GSTIN' },
  { value: 'pincode', label: 'PIN code' },
];
const SECTIONS: AccountSection[] = ['business', 'contact'];

const TITLE = 'Registration form';
const DESCRIPTION = 'What brokers fill in when they register in the app. Open a field to edit it.';

/**
 * The app's registration form, which is also the Channel Partner account in Salesforce: what brokers fill
 * in, the Account field each value is saved to, and the key Salesforce's endpoint expects for it.
 */
export function AccountFormCard({ onStatus }: { onStatus: (s?: SectionStatus) => void }) {
  const form = useAsync(() => settingsApi.getAccountForm());
  const [fields, setFields] = useState<AccountField[]>();
  const [customized, setCustomized] = useState<boolean>();
  const [busy, setBusy] = useState<'save' | 'reset'>();
  const [notice, setNotice] = useState<NoticeMessage>();

  const dirty = fields !== undefined;

  useEffect(() => onStatus(dirty ? { label: 'Unsaved', tone: 'warning' } : undefined), [dirty, onStatus]);

  if (!form.data) {
    return (
      <SettingsSection title={TITLE} description={DESCRIPTION}>
        {form.error ? <ErrorState message={form.error} onRetry={form.reload} /> : <Loading />}
      </SettingsSection>
    );
  }
  const rows = fields ?? form.data.fields;
  const sections = form.data.sections;
  const savedKeys = new Set(form.data.fields.map((f) => f.key));

  const save = async () => {
    const missing = rows.find((f) => !f.label.trim() || !f.sfField.trim());
    if (missing) {
      const name = missing.label.trim() || 'Untitled field';
      return setNotice({ kind: 'error', text: `“${name}” needs a label and a Salesforce field (API name).` });
    }
    setBusy('save');
    try {
      const saved = await settingsApi.saveAccountForm(
        rows.map((f) => ({ ...f, label: f.label.trim(), sfField: f.sfField.trim(), endpointKey: f.endpointKey.trim() })),
      );
      setFields(undefined);
      forgetAccountForm();
      form.reload();
      setCustomized(saved.customized);
      setNotice({
        kind: 'success',
        text: 'Saved. New registrations use this form, and approved accounts are sent to Salesforce with these fields.',
      });
    } catch (err) {
      setNotice({ kind: 'error', text: (err as Error).message });
    } finally {
      setBusy(undefined);
    }
  };

  const reset = async () => {
    if (!window.confirm('Go back to the default account form? Fields you added will be removed.')) return;
    setBusy('reset');
    try {
      const saved = await settingsApi.resetAccountForm();
      setFields(undefined);
      forgetAccountForm();
      form.reload();
      setCustomized(saved.customized);
      setNotice({ kind: 'success', text: 'Back to the default form.' });
    } catch (err) {
      setNotice({ kind: 'error', text: (err as Error).message });
    } finally {
      setBusy(undefined);
    }
  };

  const isCustom = customized ?? form.data.customized;

  return (
    <SettingsSection
      title={TITLE}
      description={DESCRIPTION}
      status={{ label: isCustom ? 'Customized' : 'Default fields', tone: 'neutral' }}
    >
      <div className="settings-form settings-wide">
        <MoreHelp title="How do fields reach Salesforce?">
          <ul>
            <li>
              When a registration is approved, each value is sent under its <strong>endpoint key</strong> and saved on the Account
              field named in <strong>Salesforce field</strong>.
            </li>
            <li>A field with no endpoint key is kept with the registration but not sent.</li>
            <li>
              A key with a dot (<code>block.key</code>) goes inside that block.
            </li>
            <li>Ask the Salesforce team to accept a new field before you add it here.</li>
            <li>Type, Is Broker, Approval Status, Record Type and Owner are set automatically.</li>
          </ul>
        </MoreHelp>

        <FieldListEditor<AccountField>
          fields={rows}
          savedKeys={savedKeys}
          types={TYPES}
          detail={(f) => sections[f.section]}
          sfFieldLocked={(f) => (f.core ? 'Fixed: login depends on this field' : undefined)}
          requiredLocked={(f) => f.core}
          endpointKeyStrip={/[^A-Za-z0-9_.]/g}
          newField={(key) => ({
            key,
            label: 'New field',
            sfField: '',
            endpointKey: '',
            type: 'text',
            section: 'business',
            required: false,
            enabled: true,
            core: false,
            options: [],
          })}
          extra={(f, update) => (
            <div className="settings-row">
              <label className="field">
                Section of the form
                <select className="select" value={f.section} onChange={(e) => update({ section: e.target.value as AccountSection })}>
                  {SECTIONS.map((s) => (
                    <option key={s} value={s}>
                      {sections[s]}
                    </option>
                  ))}
                </select>
              </label>
              {!f.core ? (
                <label className="field">
                  Default value (optional)
                  <input
                    className="input"
                    value={f.defaultValue ?? ''}
                    maxLength={100}
                    onChange={(e) => update({ defaultValue: e.target.value })}
                  />
                </label>
              ) : null}
            </div>
          )}
          onChange={(next) => {
            setFields(next);
            setNotice(undefined);
          }}
          disabled={!!busy}
        />

        <FormSaveBar
          notice={notice}
          dirty={dirty}
          busy={busy}
          customized={isCustom}
          onSave={save}
          onDiscard={() => {
            setFields(undefined);
            setNotice(undefined);
          }}
          onReset={reset}
        />
      </div>
    </SettingsSection>
  );
}

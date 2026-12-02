import { useEffect, useState } from 'react';
import { settingsApi } from '@/api/services';
import { FieldListEditor, FormSaveBar } from '@/components/FieldListEditor';
import { MoreHelp, SettingsSection, type NoticeMessage, type SectionStatus } from '@/components/settings';
import { ErrorState, Loading } from '@/components/ui';
import { useAsync } from '@/hooks/useAsync';
import type { LeadField, LeadFieldType } from '@/types';

const TYPES: { value: LeadFieldType; label: string }[] = [
  { value: 'text', label: 'Text' },
  { value: 'textarea', label: 'Long text' },
  { value: 'phone', label: 'Mobile number' },
  { value: 'email', label: 'Email' },
  { value: 'date', label: 'Date' },
  { value: 'number', label: 'Number' },
  { value: 'picklist', label: 'Dropdown' },
];

const TITLE = 'Lead form';
const DESCRIPTION = 'What brokers fill in when they create a lead in the app. Open a field to edit it.';

/** The broker app's "create lead" form: which fields brokers fill in and where each goes in Salesforce. */
export function LeadFormCard({ onStatus }: { onStatus: (s?: SectionStatus) => void }) {
  const form = useAsync(() => settingsApi.getLeadForm());
  const [fields, setFields] = useState<LeadField[]>();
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
  const alwaysRequired = new Set(form.data.alwaysRequired);

  const savedKeys = new Set(form.data.fields.map((f) => f.key));
  const save = async () => {
    const missing = rows.find((f) => !f.label.trim() || !f.sfField.trim());
    if (missing) {
      const name = missing.label.trim() || 'Untitled field';
      return setNotice({ kind: 'error', text: `“${name}” needs a label and a Salesforce field (API name).` });
    }
    setBusy('save');
    try {
      const saved = await settingsApi.saveLeadForm(
        rows.map((f) => ({ ...f, label: f.label.trim(), sfField: f.sfField.trim(), endpointKey: (f.endpointKey ?? '').trim() })),
      );
      setFields(undefined);
      form.reload();
      setCustomized(saved.customized);
      setNotice({ kind: 'success', text: 'Saved. Brokers see the new form the next time they open “Create Lead”.' });
    } catch (err) {
      setNotice({ kind: 'error', text: (err as Error).message });
    } finally {
      setBusy(undefined);
    }
  };

  const reset = async () => {
    if (!window.confirm('Go back to the default lead form? Fields you added will be removed.')) return;
    setBusy('reset');
    try {
      const saved = await settingsApi.resetLeadForm();
      setFields(undefined);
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
              Each value is sent to Salesforce under its <strong>endpoint key</strong>. A field with no endpoint key is kept with the
              app’s copy of the lead but not sent.
            </li>
            <li>Dropdowns must use Salesforce’s exact picklist values, or Salesforce refuses the lead.</li>
            <li>Ask the Salesforce team to accept a new key before you add it here.</li>
            <li>The broker who submits the lead is added automatically.</li>
          </ul>
        </MoreHelp>

        <FieldListEditor<LeadField>
          fields={rows}
          savedKeys={savedKeys}
          types={TYPES}
          sfFieldLocked={(f) => (f.type === 'project' ? 'Set on the server' : undefined)}
          requiredLocked={(f) => alwaysRequired.has(f.key)}
          endpointKeyStrip={/[^A-Za-z0-9_]/g}
          newField={(key) => ({
            key,
            label: 'New field',
            sfField: '',
            endpointKey: '',
            type: 'text',
            required: false,
            enabled: true,
            core: false,
            options: [],
          })}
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

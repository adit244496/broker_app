import { useState, type ReactNode } from 'react';
import { Notice, type NoticeMessage } from './settings';

interface FormField {
  key: string;
  label: string;
  sfField: string;
  endpointKey: string;
  type: string;
  required: boolean;
  enabled: boolean;
  core: boolean;
  options: string[];
}

/** "Office size" -> "office_size"; unique among the form's keys. */
function keyFor(label: string, taken: Set<string>) {
  const base = label.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '').replace(/^(\d)/, 'f_$1').slice(0, 36) || 'field';
  let key = base;
  for (let i = 2; taken.has(key); i++) key = `${base}_${i}`;
  return key;
}

interface Props<T extends FormField> {
  fields: T[];
  /** Keys already saved on the server: they never change, whatever the label becomes. */
  savedKeys: Set<string>;
  types: { value: string; label: string }[];
  /** Why the Salesforce field can't be edited, if it can't. */
  sfFieldLocked: (f: T) => string | undefined;
  requiredLocked: (f: T) => boolean;
  /** Characters dropped from the endpoint key as it's typed. */
  endpointKeyStrip: RegExp;
  newField: (key: string) => T;
  onChange: (fields: T[]) => void;
  /** Shown next to the type in the list, e.g. the form section. */
  detail?: (f: T) => string;
  /** More inputs for this form only. */
  extra?: (f: T, update: (patch: Partial<T>) => void) => ReactNode;
  disabled?: boolean;
}

/** The fields of a form in the broker app: a short list to scan and reorder, each opening to edit its details. */
export function FieldListEditor<T extends FormField>(p: Props<T>) {
  const { fields } = p;
  const [open, setOpen] = useState<number>();

  const typeLabel = (f: T) => (f.type === 'project' ? 'Project picker' : (p.types.find((t) => t.value === f.type)?.label ?? f.type));

  const update = (i: number, patch: Partial<T>) => {
    p.onChange(
      fields.map((f, j) => {
        if (j !== i) return f;
        const next = { ...f, ...patch };
        // A field that isn't saved yet takes its key from its label.
        if (patch.label !== undefined && !p.savedKeys.has(f.key)) {
          next.key = keyFor(patch.label, new Set(fields.filter((_, k) => k !== i).map((r) => r.key)));
        }
        return next;
      }),
    );
  };
  const move = (i: number, by: number) => {
    const to = i + by;
    const next = [...fields];
    const [f] = next.splice(i, 1);
    next.splice(to, 0, f!);
    setOpen(open === i ? to : open === to ? i : open);
    p.onChange(next);
  };
  const remove = (i: number) => {
    const f = fields[i]!;
    const warning = `Remove “${f.label}”? Brokers won't be asked for it, and it won't be sent to Salesforce.`;
    if (p.savedKeys.has(f.key) && !window.confirm(warning)) return;
    setOpen(undefined);
    p.onChange(fields.filter((_, j) => j !== i));
  };
  const add = () => {
    p.onChange([...fields, p.newField(keyFor('New field', new Set(fields.map((f) => f.key))))]);
    setOpen(fields.length);
  };

  return (
    <fieldset className="field-editor" disabled={p.disabled}>
      <legend className="visually-hidden">Form fields</legend>
      <ol className="field-list">
        {fields.map((f, i) => {
          const isOpen = open === i;
          const name = f.label.trim() || 'Untitled field';
          const set = (patch: Partial<FormField>) => update(i, patch as Partial<T>);
          const locked = p.sfFieldLocked(f);
          return (
            <li key={i} className={`field-item${isOpen ? ' open' : ''}${f.enabled ? '' : ' off'}`}>
              <div className="field-row">
                <span className="field-move">
                  <button type="button" aria-label={`Move ${name} up`} disabled={i === 0} onClick={() => move(i, -1)}>
                    ↑
                  </button>
                  <button type="button" aria-label={`Move ${name} down`} disabled={i === fields.length - 1} onClick={() => move(i, 1)}>
                    ↓
                  </button>
                </span>
                <button type="button" className="field-summary" aria-expanded={isOpen} onClick={() => setOpen(isOpen ? undefined : i)}>
                  <span className="field-name">
                    <strong>{name}</strong>
                    <small>
                      {typeLabel(f)}
                      {p.detail ? ` · ${p.detail(f)}` : ''}
                    </small>
                  </span>
                  <span className="field-tags">
                    {!f.label.trim() || !f.sfField.trim() ? <span className="pill pill-danger">Incomplete</span> : null}
                    {!f.enabled ? (
                      <span className="pill pill-neutral">Hidden</span>
                    ) : f.required ? (
                      <span className="pill pill-info">Required</span>
                    ) : null}
                    {f.enabled && !f.endpointKey ? <span className="pill pill-warning">Not sent to Salesforce</span> : null}
                  </span>
                  <span className="field-edit">{isOpen ? 'Close' : 'Edit'}</span>
                </button>
              </div>

              {isOpen ? (
                <div className="field-details">
                  <div className="settings-row">
                    <label className="field">
                      Label in the app
                      <input className="input" value={f.label} maxLength={60} onChange={(e) => set({ label: e.target.value })} />
                    </label>
                    <label className="field">
                      Type
                      {f.core ? (
                        <input className="input" value={typeLabel(f)} disabled />
                      ) : (
                        <select className="select" value={f.type} onChange={(e) => set({ type: e.target.value })}>
                          {p.types.map((t) => (
                            <option key={t.value} value={t.value}>
                              {t.label}
                            </option>
                          ))}
                        </select>
                      )}
                    </label>
                  </div>

                  {f.type === 'picklist' ? (
                    <label className="field">
                      Dropdown options, separated by commas
                      <input
                        className="input"
                        value={f.options.join(', ')}
                        onChange={(e) => set({ options: e.target.value.split(',').map((o) => o.trimStart()) })}
                        onBlur={(e) => set({ options: e.target.value.split(',').map((o) => o.trim()).filter(Boolean) })}
                      />
                    </label>
                  ) : null}

                  {p.extra?.(f, (patch) => update(i, patch))}

                  <div className="settings-row">
                    <label className="field">
                      Salesforce field (API name)
                      <input
                        className="input mono"
                        value={f.sfField}
                        placeholder="Field_Name__c"
                        disabled={!!locked}
                        onChange={(e) => set({ sfField: e.target.value.replace(/[^A-Za-z0-9_]/g, '') })}
                      />
                      {locked ? <small>{locked}</small> : null}
                    </label>
                    <label className="field">
                      Endpoint key
                      <input
                        className="input mono"
                        value={f.endpointKey ?? ''}
                        placeholder="Empty = not sent"
                        onChange={(e) => set({ endpointKey: e.target.value.replace(p.endpointKeyStrip, '') })}
                      />
                    </label>
                  </div>

                  <div className="field-foot">
                    <label className="settings-check">
                      <input type="checkbox" checked={f.enabled} disabled={f.core} onChange={(e) => set({ enabled: e.target.checked })} />
                      <span>Show in the app</span>
                    </label>
                    <label className="settings-check">
                      <input
                        type="checkbox"
                        checked={f.required}
                        disabled={p.requiredLocked(f)}
                        onChange={(e) => set({ required: e.target.checked })}
                      />
                      <span>Required</span>
                    </label>
                    {f.core ? (
                      <small className="muted">Core field: can’t be hidden or removed</small>
                    ) : (
                      <button type="button" className="btn btn-danger btn-small" onClick={() => remove(i)}>
                        Remove field
                      </button>
                    )}
                  </div>
                </div>
              ) : null}
            </li>
          );
        })}
      </ol>
      <button type="button" className="btn btn-secondary field-add" onClick={add}>
        + Add field
      </button>
    </fieldset>
  );
}

/** Save / discard / reset, kept in view while a long list of fields scrolls. */
export function FormSaveBar({
  notice,
  dirty,
  busy,
  customized,
  onSave,
  onDiscard,
  onReset,
}: {
  notice?: NoticeMessage;
  dirty: boolean;
  busy?: 'save' | 'reset';
  customized: boolean;
  onSave: () => void;
  onDiscard: () => void;
  onReset: () => void;
}) {
  return (
    <div className="save-bar">
      <Notice notice={notice} />
      <button type="button" className="btn btn-primary" onClick={onSave} disabled={!!busy || !dirty}>
        {busy === 'save' ? 'Saving…' : 'Save changes'}
      </button>
      {dirty ? (
        <>
          <button type="button" className="btn btn-ghost" onClick={onDiscard} disabled={!!busy}>
            Discard
          </button>
          <span className="muted">You have unsaved changes</span>
        </>
      ) : null}
      {customized ? (
        <button type="button" className="btn btn-ghost save-bar-end" onClick={onReset} disabled={!!busy}>
          {busy === 'reset' ? 'Resetting…' : 'Reset to default'}
        </button>
      ) : null}
    </div>
  );
}

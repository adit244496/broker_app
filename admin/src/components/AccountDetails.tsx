import { useState } from 'react';
import { brokerApi, settingsApi } from '@/api/services';
import { useAsync } from '@/hooks/useAsync';
import type { AccountField, AccountForm, Broker, BrokerDocument } from '@/types';

// One fetch for every card on a page; Settings clears it when the form is saved.
let cached: Promise<AccountForm> | undefined;
export const forgetAccountForm = () => {
  cached = undefined;
};

/**
 * A broker's account details, listed the way Settings -> Account form defines them (labels, order,
 * sections).
 */
export function AccountDetails({ broker, extra = [] }: { broker: Broker; extra?: [string, string | undefined][] }) {
  const form = useAsync(() => {
    cached ??= settingsApi.getAccountForm().catch((e) => {
      cached = undefined;
      throw e;
    });
    return cached;
  });
  const fields = form.data?.fields.filter((f) => f.enabled);
  const rows = fields ? detailRows(fields, broker.raw) : fallbackRows(broker);
  return (
    <>
      <dl className="details">
        {[...rows, ...extra].map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{value || '—'}</dd>
          </div>
        ))}
      </dl>
      {broker.documents.length ? <Documents items={broker.documents} /> : null}
    </>
  );
}

/** Each number the broker gave next to the document they uploaded for it, to check one against the other. */
function Documents({ items }: { items: BrokerDocument[] }) {
  const [opening, setOpening] = useState<number>();
  const [error, setError] = useState<string>();

  const open = async (id: number) => {
    // Opened on the click itself (popup blockers), then pointed at the file once it's here.
    const tab = window.open('', '_blank');
    setOpening(id);
    setError(undefined);
    try {
      const url = URL.createObjectURL(await brokerApi.openDocument(id));
      if (tab) tab.location.href = url;
      else window.location.href = url;
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch (e) {
      tab?.close();
      setError((e as Error).message);
    } finally {
      setOpening(undefined);
    }
  };

  return (
    <div className="broker-documents">
      <h3>Documents</h3>
      {error ? (
        <div className="alert alert-error" role="alert">
          {error}
        </div>
      ) : null}
      <ul>
        {items.map((d) => {
          const id = d.id;
          return (
            <li key={d.key}>
              <span>
                {d.label}
                <span className="sub">{d.number || '—'}</span>
              </span>
              {id !== null ? (
                <button type="button" className="btn btn-secondary btn-small" disabled={opening === id} title={d.filename ?? undefined} onClick={() => open(id)}>
                  {opening === id ? 'Opening…' : 'View document'}
                </button>
              ) : (
                <span className="muted">Not uploaded</span>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

const text = (v: unknown) => (v === null || v === undefined || v === '' ? undefined : String(v));

function detailRows(fields: AccountField[], raw: Record<string, unknown>): [string, string | undefined][] {
  return fields.map((f) => [f.label, text(raw[f.sfField])]);
}

/** Until the form has loaded. */
function fallbackRows(b: Broker): [string, string | undefined][] {
  return [
    ['Mobile', `${b.countryCode ?? ''} ${b.cpMobile}`.trim()],
    ['Email', b.cpEmail],
    ['RERA No', b.reraNo],
    ['PAN', b.pan],
    ['GSTIN', b.gstin],
    ['Address', b.cpAddress],
  ];
}

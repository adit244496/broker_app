import { Fragment, useState } from 'react';
import { Link } from 'react-router';
import type { LeadRequest, LinkedLead } from '@/types';
import { formatDate, toDateKey } from '@/utils/format';

const VISIT_LABEL = {
  done: 'Visit done',
  passed: 'Date passed, not confirmed as done',
  planned: 'Planned',
  requested: 'Requested by the broker',
} as const;

export type Settle =
  | { kind: 'pick'; request: LeadRequest; rejectOthers: boolean; visitDate?: string }
  | { kind: 'keep'; lead: LinkedLead };

/**
 * One customer submitted more than once: every lead and submission side by side, the first site visit on top, so a
 * reviewer can pick which one stays. `requests`: the waiting ones this reviewer may decide.
 */
export function DuplicateGroup({
  requests,
  manager,
  busy,
  onSettle,
  onReject,
}: {
  requests: LeadRequest[];
  /** An HOD or sales manager: brokers without a lead in their projects can't be opened. */
  manager: boolean;
  busy: boolean;
  onSettle: (s: Settle) => void;
  onReject: (r: LeadRequest) => void;
}) {
  // Each request lists the same leads; one may also know of a lead only Salesforce has.
  const linked = requests.reduce((a, r) => (r.linked.length > a.length ? r.linked : a), requests[0]!.linked);
  const active = linked.filter((d) => d.active);
  const first = linked.find((d) => d.first);
  const [choice, setChoice] = useState<LinkedLead>();
  const [visitDate, setVisitDate] = useState('');
  const [rejectOthers, setRejectOthers] = useState(true);
  const [expanded, setExpanded] = useState<string>();
  const customer = requests[0]!;
  const chosen = requests.find((r) => r.id === choice?.id);
  const others = requests.length - (chosen ? 1 : 0);

  const choose = (d: LinkedLead) => {
    setChoice(d);
    setVisitDate('');
    setRejectOthers(true);
  };

  return (
    <article className="lead-request is-duplicate">
      <header>
        <div>
          <strong>
            {customer.firstName} {customer.lastName}
          </strong>{' '}
          · {customer.mobile} <span className="badge duplicate-badge">{active.length} leads for this customer</span>
          <p className="duplicate-summary">
            {first?.first === 'done' ? (
              <>
                First site visit: <strong>{first.broker ?? first.id}</strong>
                {first.visit.date ? `, ${formatDate(first.visit.date)}` : ''}
              </>
            ) : first ? (
              <>
                No site visit is marked done yet. Earliest visit date: <strong>{first.broker ?? first.id}</strong>, {formatDate(first.visit.date)}
              </>
            ) : (
              'No site visit yet.'
            )}
          </p>
        </div>
      </header>

      <div className="table-wrap">
        <table className="duplicate-table">
          <thead>
            <tr>
              <th>Channel partner</th>
              <th>Site visit</th>
              <th>Project</th>
              <th>Status</th>
              <th>Submitted</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {linked.map((d, i) => {
              const key = d.id ?? `sf-${i}`;
              const request = requests.find((r) => r.id === d.id);
              return (
                <Fragment key={key}>
                  <tr className={d.first === 'done' ? 'first-visit' : d.active ? '' : 'inactive'}>
                    <td>
                      {d.broker && d.partnerId && (!manager || requests.some((r) => r.brokerId === d.partnerId)) ? <Link to={`/brokers/${d.partnerId}`}>{d.broker}</Link> : (d.broker ?? '—')}
                      {d.first ? (
                        <span className={`badge ${d.first === 'done' ? 'first-badge' : 'earliest-badge'}`}>
                          {d.first === 'done' ? '★ First site visit' : 'Earliest visit date'}
                        </span>
                      ) : null}
                    </td>
                    <td>
                      {d.visit.date ? formatDate(d.visit.date) : '—'}
                      {d.visit.state ? <span className="sub">{VISIT_LABEL[d.visit.state]}</span> : null}
                    </td>
                    <td>{d.project ?? '—'}</td>
                    <td>
                      {d.status}
                      <span className="sub">{d.kind === 'request' ? 'Not in Salesforce' : 'In Salesforce'}</span>
                    </td>
                    <td>
                      {formatDate(d.submitted)}
                      <button type="button" className="link-button" aria-expanded={expanded === key} onClick={() => setExpanded(expanded === key ? undefined : key)}>
                        {expanded === key ? 'Hide history' : 'Details & history'}
                      </button>
                    </td>
                    <td className="num">
                      {!d.active ? null : request ? (
                        <div className="row-actions">
                          <button className="btn btn-primary btn-small" disabled={busy} onClick={() => choose(d)}>
                            Pick this
                          </button>
                          <button className="btn btn-danger btn-small" disabled={busy} onClick={() => onReject(request)}>
                            Reject
                          </button>
                        </div>
                      ) : d.kind === 'request' ? (
                        <span className="sub">Its project’s approvers decide</span>
                      ) : (
                        <button className="btn btn-primary btn-small" disabled={busy} onClick={() => choose(d)}>
                          Keep this
                        </button>
                      )}
                    </td>
                  </tr>
                  {expanded === key ? (
                    <tr className="duplicate-details">
                      <td colSpan={6}>
                        {d.id ? <p className="sub">{d.id}</p> : null}
                        {request?.syncError ? <p className="danger-text">Not sent last time: {request.syncError}</p> : null}
                        {d.steps.length ? (
                          <ul>
                            {d.steps.map((s, j) => (
                              <li key={j}>{[formatDate(s.date ?? undefined), s.label, s.by && `by ${s.by}`, s.note].filter(Boolean).join(' · ')}</li>
                            ))}
                          </ul>
                        ) : null}
                        {request ? <LeadDetails request={request} /> : null}
                      </td>
                    </tr>
                  ) : null}
                </Fragment>
              );
            })}
          </tbody>
        </table>
      </div>

      {choice ? (
        <div className="duplicate-confirm">
          {chosen ? (
            <>
              <p>
                Send <strong>{choice.broker}</strong>’s lead to Salesforce?
              </p>
              <label className="visit-date">
                Suggest a new visit date (optional)
                <input className="input" type="date" min={toDateKey(new Date())} value={visitDate} onChange={(e) => setVisitDate(e.target.value)} />
              </label>
              {others ? (
                <label>
                  <input type="checkbox" checked={rejectOthers} onChange={(e) => setRejectOthers(e.target.checked)} /> Reject the other {others} waiting for this
                  customer
                </label>
              ) : null}
            </>
          ) : (
            <p>
              Keep <strong>{choice.broker ?? 'the lead in Salesforce'}</strong>’s lead and reject the {others} waiting for this customer?
            </p>
          )}
          <div className="row-actions">
            <button
              className="btn btn-success"
              disabled={busy}
              onClick={() => onSettle(chosen ? { kind: 'pick', request: chosen, rejectOthers: rejectOthers && others > 0, visitDate } : { kind: 'keep', lead: choice })}
            >
              {busy ? 'Saving…' : 'Confirm'}
            </button>
            <button className="btn btn-ghost" disabled={busy} onClick={() => setChoice(undefined)}>
              Cancel
            </button>
          </div>
        </div>
      ) : null}
    </article>
  );
}

/** Everything the broker entered. */
export function LeadDetails({ request }: { request: LeadRequest }) {
  return (
    <dl className="lead-details">
      {request.details.map((d) => (
        <div key={d.label}>
          <dt>{d.label}</dt>
          <dd>{d.value}</dd>
        </div>
      ))}
    </dl>
  );
}

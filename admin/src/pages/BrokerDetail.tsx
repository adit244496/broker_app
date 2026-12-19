import { useState } from 'react';
import { Link, useParams } from 'react-router';
import { brokerApi, enquiryApi, projectApi } from '@/api/services';
import { DeletedBadge } from './Brokers';
import { useAuth } from '@/auth';
import { AccountDetails } from '@/components/AccountDetails';
import { BrokerProjects } from '@/components/BrokerProjects';
import { BarList } from '@/components/charts';
import { BrokerStatusBadge, Card, EmptyState, ErrorState, Loading, PageHeader, StatTile, StatusBadge } from '@/components/ui';
import { useAsync } from '@/hooks/useAsync';
import { ENQUIRY_STATUSES, type BrokerProjectChoice, type BrokerWithStats } from '@/types';
import { formatDate } from '@/utils/format';
import { conversion } from '@/utils/metrics';

const RECENT_LIMIT = 15;

export function BrokerDetailPage() {
  const { id = '' } = useParams();
  // Sales managers only look: registrations, RERA numbers and visibility are the HODs' and admins'.
  const role = useAuth().user?.role;
  const canDecide = role !== 'sales_manager';
  const broker = useAsync(() => brokerApi.get(id), id);
  const enquiries = useAsync(() => enquiryApi.list({ brokerId: id }), id);

  if (broker.error && !broker.data) {
    return (
      <>
        <Link className="back" to="/brokers">
          ← Brokers
        </Link>
        <ErrorState message={broker.error} onRetry={broker.reload} />
      </>
    );
  }
  if (!broker.data) return <Loading />;
  const b = broker.data;
  const s = b.stats;
  const list = enquiries.data ?? [];

  return (
    <>
      <Link className="back" to="/brokers">
        ← Brokers
      </Link>
      <PageHeader
        title={b.accountName}
        subtitle={
          <>
            <BrokerStatusBadge status={b.status} />
            {b.deletedAt ? <DeletedBadge /> : null} &nbsp;Registered {formatDate(b.createdDate)}
          </>
        }
        actions={
          canDecide && (b.status === 'Pending Approval' || b.status === 'Approved') ? (
            <Link className="btn btn-primary" to="/approvals">
              Review registration
            </Link>
          ) : null
        }
      />

      {b.deletedAt ? <DeletedNotice broker={b} canRestore={role === 'admin'} onRestored={broker.reload} /> : null}

      {b.reraPending ? (
        <div className="alert alert-warning" role="status">
          RERA not approved yet, so this broker can’t submit leads. {!canDecide || b.status === 'Pending Approval' ? null : <Link to="/approvals?tab=rera">Record their RERA number</Link>}
        </div>
      ) : null}

      <div className="stats">
        <StatTile label="Leads" value={s.enquiries} hint="All time" />
        <StatTile label="Open" value={s.open} hint="Not yet booked or lost" />
        <StatTile label="Visits confirmed" value={s.visitsConfirmed} hint="Visit date still ahead" />
        <StatTile label="Visits done" value={s.visitsDone} hint={`${conversion(s.visitsDone, s.enquiries)} of leads`} />
        <StatTile label="Qualified" value={s.bookings} hint={`${conversion(s.bookings, s.enquiries)} conversion`} />
        <StatTile label="Booked" value={s.booked} hint={`${conversion(s.booked, s.enquiries)} of leads`} accent />
      </div>

      <div className="grid grid-3-1" style={{ marginBottom: 16 }}>
        <Card title="Details">
          <AccountDetails
            broker={b}
            extra={[
              ['Account owner', b.ownerName],
              ['Last lead', s.lastEnquiryDate ? formatDate(s.lastEnquiryDate) : undefined],
            ]}
          />
        </Card>
        <Card title="Pipeline">
          {enquiries.data ? (
            <BarList
              unit="leads"
              data={ENQUIRY_STATUSES.map((st) => ({ key: st, label: st, value: list.filter((e) => e.status === st).length }))}
            />
          ) : enquiries.error ? (
            <EmptyState title="No lead data" message={enquiries.error} />
          ) : (
            <Loading />
          )}
        </Card>
      </div>

      <ProjectsCard key={b.id} broker={b} canEdit={canDecide && b.status !== 'Pending Approval' && b.status !== 'Rejected'} />

      <Card
        title="Recent leads"
        note={list.length > RECENT_LIMIT ? <Link to={`/enquiries?broker=${b.id}`}>View all {list.length}</Link> : undefined}
      >
        {enquiries.error && !enquiries.data ? (
          <ErrorState message={enquiries.error} onRetry={enquiries.reload} />
        ) : !enquiries.data ? (
          <Loading />
        ) : list.length ? (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Lead</th>
                  <th>Customer</th>
                  <th>Project</th>
                  <th>Status</th>
                  <th>Created</th>
                </tr>
              </thead>
              <tbody>
                {list.slice(0, RECENT_LIMIT).map((e) => (
                  <tr key={e.id}>
                    <td>{e.enquiryNumber}</td>
                    <td>
                      {e.firstName} {e.lastName}
                      <span className="sub">{e.mobile}</span>
                    </td>
                    <td>
                      {e.projectName}
                      <span className="sub">{e.configuration}</span>
                    </td>
                    <td>
                      <StatusBadge status={e.status} />
                      {e.opportunityStage ? <span className="sub">Opportunity: {e.opportunityStage}</span> : null}
                    </td>
                    <td>{formatDate(e.createdDate)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <EmptyState title="No leads yet" />
        )}
      </Card>
    </>
  );
}

/** The broker deleted their account in the app; an admin can restore it. */
function DeletedNotice({ broker: b, canRestore, onRestored }: { broker: BrokerWithStats; canRestore: boolean; onRestored: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const restore = async () => {
    if (!window.confirm(`Restore ${b.accountName}'s account? They'll be able to log in to the app again with a code, and will be emailed that their account is restored.`)) return;
    setBusy(true);
    setError(undefined);
    try {
      await brokerApi.restore(b.id);
      onRestored();
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  };
  return (
    <div className="alert alert-error" role="status">
      <div>
        <strong>Deleted by the broker on {formatDate(b.deletedAt)}.</strong> They deleted their account in the app, so they can’t log in or register
        again with the same email or mobile number. Their leads and history stay in Salesforce.
        {canRestore ? ' If they want to use the app again, restore the account.' : ' An admin can restore it if they want to use the app again.'}
      </div>
      {error ? <div style={{ marginTop: 8 }}>{error}</div> : null}
      {canRestore ? (
        <button type="button" className="btn btn-primary btn-small" style={{ marginTop: 10 }} disabled={busy} onClick={restore}>
          {busy ? 'Restoring…' : 'Restore account'}
        </button>
      ) : null}
    </div>
  );
}

/** The projects the broker sees, and for HODs and admins the form to change them. */
function ProjectsCard({ broker: b, canEdit }: { broker: BrokerWithStats; canEdit: boolean }) {
  const isAdmin = (useAuth().user?.role ?? 'admin') === 'admin';
  const projects = useAsync(() => projectApi.list());
  const [access, setAccess] = useState<BrokerProjectChoice | undefined>(b.projectAccess);
  const [draft, setDraft] = useState<BrokerProjectChoice>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();

  const save = async (choice: BrokerProjectChoice) => {
    const none = !choice.all && !choice.projectIds.length;
    if (none && !window.confirm(`No projects selected. ${b.accountName} won’t see ${isAdmin ? 'any project' : 'any of your projects'} in the app. Save anyway?`)) return;
    setBusy(true);
    setError(undefined);
    try {
      setAccess(await brokerApi.setProjects(b.id, choice));
      setDraft(undefined);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const visible = (projects.data ?? []).filter((p) => access?.projectIds.includes(p.id));
  return (
    <Card
      title="Projects in the app"
      className="broker-projects"
      note={
        canEdit && access && projects.data && !draft ? (
          <button
            type="button"
            className="btn btn-secondary btn-small"
            // "All" isn't an HOD's to give: theirs start from what the broker sees now.
            onClick={() => setDraft({ all: isAdmin && access.all, projectIds: access.projectIds })}
          >
            Edit
          </button>
        ) : undefined
      }
    >
      {projects.error && !projects.data ? (
        <ErrorState message={projects.error} onRetry={projects.reload} />
      ) : !projects.data ? (
        <Loading />
      ) : draft ? (
        <div className="settings-form">
          {error ? (
            <div className="alert alert-error" role="alert" style={{ margin: 0 }}>
              {error}
            </div>
          ) : null}
          <BrokerProjects projects={projects.data} value={draft} onChange={setDraft} canGiveAll={isAdmin} />
          <div className="settings-actions">
            <button type="button" className="btn btn-primary" disabled={busy} onClick={() => save(draft)}>
              {busy ? 'Saving…' : 'Save'}
            </button>
            <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => setDraft(undefined)}>
              Cancel
            </button>
          </div>
        </div>
      ) : visible.length ? (
        <>
          <div className="chips">
            {visible.map((p) => (
              <span className="chip" key={p.id}>
                {p.name}
              </span>
            ))}
          </div>
          {access?.all ? <p className="table-foot">Sees every project open to all brokers, also ones added later.</p> : null}
        </>
      ) : (
        <EmptyState title="No projects visible" />
      )}
    </Card>
  );
}

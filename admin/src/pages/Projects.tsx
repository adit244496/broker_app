import { useMemo, useState } from 'react';
import { projectApi } from '@/api/services';
import { useAuth } from '@/auth';
import { BrokerStatusBadge, Card, EmptyState, ErrorState, Loading, PageHeader } from '@/components/ui';
import { useAsync } from '@/hooks/useAsync';
import type { BrokerageTerms, BrokerWithStats, ProjectAccess, ProjectMedia, ProjectManager, ProjectWithAccess } from '@/types';
import { brokerageLabel, ProjectBrokerageEditor } from './ProjectBrokerageEditor';
import { ProjectMediaEditor } from './ProjectMediaEditor';
import { ProjectContentEditor } from './ProjectContentEditor';
import { ProjectManagersEditor } from './ProjectManagersEditor';

/** "All brokers", "3 brokers", "Hidden from all brokers". */
export function accessLabel(access: ProjectAccess) {
  if (!access.restricted) return 'All brokers';
  const n = access.brokerIds.length;
  if (!n) return 'Hidden from all brokers';
  return `${n} selected broker${n === 1 ? '' : 's'}`;
}

function AccessBadge({ access }: { access: ProjectAccess }) {
  const kind = !access.restricted ? 'all' : access.brokerIds.length ? 'some' : 'none';
  return <span className={`badge access-${kind}`}>{accessLabel(access)}</span>;
}

/** "Icon · Cover · 2 videos", or a nudge when nothing is added yet. */
function mediaSummary(m: ProjectMedia) {
  const parts = [
    m.iconUrl ? 'Icon' : '',
    m.coverUrl || m.salesforceImageUrl ? 'Cover' : '',
    m.videos.length ? `${m.videos.length} video${m.videos.length === 1 ? '' : 's'}` : '',
  ].filter(Boolean);
  return parts.length ? parts.join(' · ') : <span className="muted">Nothing added</span>;
}

// Brokers worth offering in the picker: those who can (or soon will) use the app.
const PICKABLE = new Set(['Active', 'Approved']);

export function ProjectsPage() {
  const { user } = useAuth();
  const isAdmin = (user?.role ?? 'admin') === 'admin';
  // HODs and sales managers get their own projects; sales managers only change the content.
  const canRun = user?.role !== 'sales_manager';
  const projects = useAsync(() => projectApi.listWithAccess());
  const brokers = useAsync(() => (canRun ? projectApi.brokerOptions() : Promise.resolve([])));
  const [saved, setSaved] = useState<Record<string, ProjectAccess>>({});
  const [savedMedia, setSavedMedia] = useState<Record<string, ProjectMedia>>({});
  const [savedManagers, setSavedManagers] = useState<Record<string, ProjectManager[]>>({});
  const [savedBrokerage, setSavedBrokerage] = useState<Record<string, BrokerageTerms>>({});
  // "access:<id>", "media:<id>", "content:<id>" or "managers:<id>": which editor is open, for which project.
  const [editing, setEditing] = useState<string>();
  const [notice, setNotice] = useState<{ kind: 'success' | 'error'; text: string }>();

  const rows = (projects.data ?? []).map((p) => ({
    ...p,
    access: saved[p.id] ?? p.access,
    media: savedMedia[p.id] ?? p.media,
    salesManagers: savedManagers[p.id] ?? p.salesManagers,
    brokerage: savedBrokerage[p.id] ?? p.brokerage,
  }));
  const current = rows.find((p) => editing === `access:${p.id}`);
  const mediaProject = rows.find((p) => editing === `media:${p.id}`);
  const managersProject = rows.find((p) => editing === `managers:${p.id}`);
  const contentProject = rows.find((p) => editing === `content:${p.id}`);
  const brokerageProject = rows.find((p) => editing === `brokerage:${p.id}`);
  const open = (what: 'access' | 'media' | 'content' | 'managers' | 'brokerage', id: string) => {
    setNotice(undefined);
    setEditing(`${what}:${id}`);
    window.scrollTo({ top: 0, behavior: 'smooth' });
  };

  return (
    <>
      <PageHeader
        title="Projects"
        subtitle={
          isAdmin
            ? 'Who sees each project, who runs it, its brokerage, and what brokers find in the app: schemes, photos, documents and videos. Projects come from Salesforce; only the ones it makes available to the app are listed.'
            : canRun
              ? 'Your projects: who sees each one, its sales managers, its brokerage, and what brokers find in the app: schemes, photos, documents and videos.'
              : 'Your projects. Upload schemes, photos, documents and videos, and brokers see them in the app straight away.'
        }
      />

      {notice ? (
        <div className={`alert alert-${notice.kind}`} role={notice.kind === 'error' ? 'alert' : 'status'}>
          {notice.text}
        </div>
      ) : null}

      {current ? (
        <AccessEditor
          key={current.id}
          project={current}
          brokers={brokers.data}
          brokersError={brokers.error}
          onCancel={() => setEditing(undefined)}
          onSaved={(access) => {
            setSaved((s) => ({ ...s, [current.id]: access }));
            setEditing(undefined);
            setNotice({ kind: 'success', text: `${current.name}: now visible to ${accessLabel(access).toLowerCase()}.` });
          }}
        />
      ) : null}

      {managersProject ? (
        <ProjectManagersEditor
          key={managersProject.id}
          project={managersProject}
          onCancel={() => setEditing(undefined)}
          onSaved={(managers) => {
            setSavedManagers((m) => ({ ...m, [managersProject.id]: managers }));
            setEditing(undefined);
            setNotice({
              kind: 'success',
              text: managers.length
                ? `${managersProject.name}: new leads are now emailed to ${managers.map((m) => m.name).join(', ')} and the admins for approval.`
                : `${managersProject.name}: only admins approve its leads now.`,
            });
          }}
        />
      ) : null}

      {brokerageProject?.brokerage ? (
        <ProjectBrokerageEditor
          key={brokerageProject.id}
          project={brokerageProject}
          terms={brokerageProject.brokerage}
          onCancel={() => setEditing(undefined)}
          onSaved={(terms) => {
            setSavedBrokerage((b) => ({ ...b, [brokerageProject.id]: terms }));
            setEditing(undefined);
            setNotice({
              kind: 'success',
              text: `${brokerageProject.name}: brokerage ${brokerageLabel(terms)}, ${terms.withdrawablePercent}% withdrawable once booked and ${terms.holdPercent}% once that's paid, for bookings from now on.`,
            });
          }}
        />
      ) : null}

      {contentProject ? (
        <Card title={`Schemes, photos, documents & videos: ${contentProject.name}`} note="Brokers see these on the project in the app" className="access-editor">
          <ProjectContentEditor key={contentProject.id} projectId={contentProject.id} />
          <div className="settings-actions" style={{ marginTop: 16 }}>
            <button className="btn btn-ghost" onClick={() => setEditing(undefined)}>
              Done
            </button>
          </div>
        </Card>
      ) : null}

      {mediaProject ? (
        <ProjectMediaEditor
          key={mediaProject.id}
          project={mediaProject}
          onClose={() => setEditing(undefined)}
          onChange={(media) => setSavedMedia((m) => ({ ...m, [mediaProject.id]: media }))}
        />
      ) : null}

      <Card>
        {projects.error && !projects.data ? (
          <ErrorState message={projects.error} onRetry={projects.reload} />
        ) : !projects.data ? (
          <Loading />
        ) : rows.length ? (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Project</th>
                  <th>Look &amp; media</th>
                  <th>Visible to</th>
                  <th>Run by</th>
                  {canRun ? <th>Brokerage</th> : null}
                  <th />
                </tr>
              </thead>
              <tbody>
                {rows.map((p) => (
                  <tr key={p.id}>
                    <td>
                      <div className="project-cell">
                        <span className="project-logo" aria-hidden="true">
                          {p.media.iconUrl ? <img src={p.media.iconUrl} alt="" /> : p.name.slice(0, 1)}
                        </span>
                        <span>
                          {p.name}
                          {p.location ? <span className="sub">{p.location}</span> : null}
                        </span>
                      </div>
                    </td>
                    <td className="media-summary">{mediaSummary(p.media)}</td>
                    <td>
                      <AccessBadge access={p.access} />
                    </td>
                    <td>
                      {p.salesManagers.length ? p.salesManagers.map((m) => (m.role === 'head' ? `${m.name} (HOD)` : m.name)).join(', ') : <span className="danger-text">None</span>}
                    </td>
                    {p.brokerage ? (
                      <td>
                        <button
                          type="button"
                          className="link-button"
                          style={{ fontSize: 14 }}
                          disabled={editing === `brokerage:${p.id}`}
                          onClick={() => open('brokerage', p.id)}
                          title="Change the brokerage"
                        >
                          {p.brokerage.brokeragePercent == null ? <span className="danger-text">Not set</span> : `${p.brokerage.brokeragePercent}%`}
                        </button>
                        <span className="sub">
                          {p.brokerage.withdrawablePercent}% first · {p.brokerage.holdPercent}% after
                        </span>
                      </td>
                    ) : null}
                    <td className="num">
                      <div className="row-actions project-actions">
                        <button className="btn btn-primary btn-small" disabled={editing === `content:${p.id}`} onClick={() => open('content', p.id)}>
                          Upload content
                        </button>
                        <button className="btn btn-secondary btn-small" disabled={editing === `media:${p.id}`} onClick={() => open('media', p.id)}>
                          Look &amp; links
                        </button>
                        {canRun ? (
                          <>
                            <button className="btn btn-secondary btn-small" disabled={editing === `access:${p.id}`} onClick={() => open('access', p.id)}>
                              Visibility
                            </button>
                            <button className="btn btn-secondary btn-small" disabled={editing === `managers:${p.id}`} onClick={() => open('managers', p.id)}>
                              People
                            </button>
                          </>
                        ) : null}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <EmptyState
            title={isAdmin ? 'No projects in the app yet' : 'No projects assigned to you yet'}
            message={!isAdmin ? 'Ask an admin to add you to your projects under Settings → HODs & sales managers.' : "Salesforce isn't making any project available to the broker app. Ask the Salesforce team to mark the projects brokers should see."}
          />
        )}
      </Card>
    </>
  );
}

function AccessEditor({
  project,
  brokers,
  brokersError,
  onCancel,
  onSaved,
}: {
  project: ProjectWithAccess;
  brokers?: BrokerWithStats[];
  brokersError?: string;
  onCancel: () => void;
  onSaved: (access: ProjectAccess) => void;
}) {
  const [restricted, setRestricted] = useState(project.access.restricted);
  const [selected, setSelected] = useState(() => new Set(project.access.brokerIds));
  const [search, setSearch] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();

  // Active/approved brokers, plus anyone selected when the editor opened (whatever their status now), so
  // unticking someone doesn't make them vanish from the list.
  const [initiallySelected] = useState(() => new Set(project.access.brokerIds));
  const options = useMemo(
    () =>
      (brokers ?? [])
        .filter((b) => PICKABLE.has(b.status) || initiallySelected.has(b.id))
        .sort((a, b) => a.accountName.localeCompare(b.accountName)),
    [brokers, initiallySelected],
  );
  const needle = search.trim().toLowerCase();
  const shown = needle
    ? options.filter((b) => [b.accountName, b.cpMobile, b.cpEmail].some((x) => (x ?? '').toLowerCase().includes(needle)))
    : options;

  const toggle = (id: string) =>
    setSelected((s) => {
      const next = new Set(s);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  const setMany = (ids: string[], on: boolean) =>
    setSelected((s) => {
      const next = new Set(s);
      ids.forEach((id) => (on ? next.add(id) : next.delete(id)));
      return next;
    });

  const save = async () => {
    if (restricted && !selected.size && !window.confirm(`No brokers selected. Hide ${project.name} from every broker?`)) return;
    setBusy(true);
    setError(undefined);
    try {
      onSaved(await projectApi.setAccess(project.id, { restricted, brokerIds: restricted ? [...selected] : [] }));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card title={`Who can see ${project.name}?`} className="access-editor">
      <div className="settings-form">
        {error ? (
          <div className="alert alert-error" role="alert" style={{ margin: 0 }}>
            {error}
          </div>
        ) : null}

        <fieldset className="choice-group">
          <legend className="visually-hidden">Visibility</legend>
          <label className={`choice ${!restricted ? 'checked' : ''}`}>
            <input type="radio" name="visibility" checked={!restricted} onChange={() => setRestricted(false)} />
            <span>
              <strong>All brokers</strong>
              <span className="choice-help">Every broker who can log in sees this project, including new ones.</span>
            </span>
          </label>
          <label className={`choice ${restricted ? 'checked' : ''}`}>
            <input type="radio" name="visibility" checked={restricted} onChange={() => setRestricted(true)} />
            <span>
              <strong>Only selected brokers</strong>
              <span className="choice-help">Everyone else can't see it, open its brochures or submit leads for it.</span>
            </span>
          </label>
        </fieldset>

        {restricted ? (
          brokersError && !brokers ? (
            <div className="alert alert-error" role="alert" style={{ margin: 0 }}>
              Couldn't load brokers: {brokersError}
            </div>
          ) : !brokers ? (
            <Loading />
          ) : (
            <div className="picker">
              <div className="picker-bar">
                <input
                  className="input search"
                  placeholder="Search broker, mobile or email"
                  aria-label="Search brokers"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                />
                <button className="btn btn-ghost" type="button" onClick={() => setMany(shown.map((b) => b.id), true)}>
                  Select {needle ? 'shown' : 'all'}
                </button>
                <button className="btn btn-ghost" type="button" onClick={() => setMany(shown.map((b) => b.id), false)}>
                  Clear {needle ? 'shown' : 'all'}
                </button>
              </div>
              <p className="field-help" style={{ margin: 0 }}>
                {selected.size} of {options.length} selected
              </p>
              <ul className="checklist" aria-label="Brokers">
                {shown.map((b) => (
                  <li key={b.id}>
                    <label>
                      <input type="checkbox" checked={selected.has(b.id)} onChange={() => toggle(b.id)} />
                      <span className="checklist-name">
                        {b.accountName}
                        <span className="sub">{b.cpMobile}</span>
                      </span>
                      {b.status !== 'Active' ? <BrokerStatusBadge status={b.status} /> : null}
                    </label>
                  </li>
                ))}
                {!shown.length ? <li className="checklist-empty">No brokers match “{search}”.</li> : null}
              </ul>
            </div>
          )
        ) : null}

        <div className="settings-actions">
          <button className="btn btn-primary" disabled={busy} onClick={save}>
            {busy ? 'Saving…' : 'Save'}
          </button>
          <button className="btn btn-ghost" disabled={busy} onClick={onCancel}>
            Cancel
          </button>
        </div>
      </div>
    </Card>
  );
}

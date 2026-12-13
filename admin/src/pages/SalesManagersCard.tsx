import { useEffect, useState, type FormEvent } from 'react';
import { Link } from 'react-router';
import { projectApi, settingsApi } from '@/api/services';
import { Notice, SettingsSection, type NoticeMessage, type SectionStatus } from '@/components/settings';
import { ErrorState, Loading } from '@/components/ui';
import { useAsync } from '@/hooks/useAsync';
import type { SalesManager } from '@/types';
import { formatDate } from '@/utils/format';

/** Who runs the projects: emailed registrations and their projects' leads; with a password they use the portal too. */
export function SalesManagersCard({ emailReady, onStatus }: { emailReady: boolean; onStatus: (s: SectionStatus) => void }) {
  const managers = useAsync(() => settingsApi.listSalesManagers());
  const [list, setList] = useState<SalesManager[]>();
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  // Whose password is being set, and the new password.
  const [pwFor, setPwFor] = useState<number>();
  const [newPw, setNewPw] = useState('');
  // Whose projects are being chosen, and the choice.
  const projects = useAsync(() => projectApi.list());
  const [projectsFor, setProjectsFor] = useState<number>();
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState<string>();
  const [notice, setNotice] = useState<NoticeMessage>();
  const rows = list ?? managers.data ?? [];
  const loaded = !!managers.data;
  const count = rows.length;

  useEffect(() => {
    if (loaded) onStatus({ label: count ? String(count) : 'None', tone: 'neutral' });
  }, [loaded, count, onStatus]);

  const add = async (e: FormEvent) => {
    e.preventDefault();
    setBusy('add');
    setNotice(undefined);
    try {
      const manager = await settingsApi.addSalesManager(name.trim(), email.trim(), password || undefined);
      setList([...rows.filter((h) => h.id !== manager.id), manager].sort((a, b) => a.name.localeCompare(b.name)));
      setName('');
      setEmail('');
      setPassword('');
      setNotice({
        kind: 'success',
        text: manager.hasPassword
          ? `${manager.name} added. Now choose their projects below. They can sign in to the portal with ${manager.email}.`
          : `${manager.name} added. Now choose their projects below.`,
      });
    } catch (err) {
      setNotice({ kind: 'error', text: (err as Error).message });
    } finally {
      setBusy(undefined);
    }
  };

  const savePassword = async (manager: SalesManager) => {
    setBusy(`pw-${manager.id}`);
    setNotice(undefined);
    try {
      await settingsApi.setSalesManagerPassword(manager.id, newPw);
      setList(rows.map((h) => (h.id === manager.id ? { ...h, hasPassword: true } : h)));
      setPwFor(undefined);
      setNewPw('');
      setNotice({
        kind: 'success',
        text: `${manager.name} can now sign in with ${manager.email} and this password. Share it with them securely; they can change it under “Change password”.`,
      });
    } catch (err) {
      setNotice({ kind: 'error', text: (err as Error).message });
    } finally {
      setBusy(undefined);
    }
  };

  const saveProjects = async (m: SalesManager) => {
    setBusy(`projects-${m.id}`);
    setNotice(undefined);
    try {
      // Only projects still in the app.
      const saved = await settingsApi.setManagerProjects(m.id, (projects.data ?? []).filter((p) => chosen.has(p.id)).map((p) => p.id));
      setList(rows.map((x) => (x.id === m.id ? saved : x)));
      setProjectsFor(undefined);
      setNotice({ kind: 'success', text: `${m.name}’s projects are saved.` });
    } catch (err) {
      setNotice({ kind: 'error', text: (err as Error).message });
    } finally {
      setBusy(undefined);
    }
  };
  const projectNames = (m: SalesManager) => (projects.data ?? []).filter((p) => m.projectIds.includes(p.id)).map((p) => p.name);

  const remove = async (manager: SalesManager) => {
    if (!window.confirm(`Remove ${manager.name}? Their unused Approve/Deny links will stop working.`)) return;
    setBusy(`remove-${manager.id}`);
    setNotice(undefined);
    try {
      await settingsApi.removeSalesManager(manager.id);
      setList(rows.filter((h) => h.id !== manager.id));
    } catch (err) {
      setNotice({ kind: 'error', text: (err as Error).message });
    } finally {
      setBusy(undefined);
    }
  };

  return (
    <SettingsSection
      title="Sales managers"
      description="Each runs one or more projects: approves those projects’ leads, sees their dashboard, leads and brokers, and uploads schemes, photos, documents and videos. They also approve new broker registrations. Set a password so they can sign in; without one they only get emails."
    >
      <div className="settings-form">
        {!emailReady ? (
          <div className="alert alert-warning" role="status" style={{ margin: 0 }}>
            Sales managers won’t receive approval emails until you <Link to="/settings/email">set up email</Link>.
          </div>
        ) : null}
        <Notice notice={notice} />
        {projects.error && !projects.data ? (
          <div className="alert alert-error" role="alert" style={{ margin: 0 }}>
            Couldn’t load the projects, so sales managers’ projects can’t be changed right now ({projects.error}).{' '}
            <button type="button" className="link-button" style={{ display: 'inline', fontSize: 'inherit' }} onClick={projects.reload}>
              Try again
            </button>
          </div>
        ) : null}

        {managers.error && !managers.data ? (
          <ErrorState message={managers.error} onRetry={managers.reload} />
        ) : !managers.data ? (
          <Loading />
        ) : rows.length ? (
          <ul className="people">
            {rows.map((h) => (
              <li key={h.id}>
                <div className="people-row">
                  <div className="people-name">
                    <strong>{h.name}</strong>
                    <small>
                      {h.email}
                      {h.createdAt ? ` · added ${formatDate(h.createdAt)}` : ''}
                    </small>
                    <small>{projectNames(h).length ? `Projects: ${projectNames(h).join(', ')}` : <span className="danger-text">No projects yet: gets no leads</span>}</small>
                  </div>
                  <span className={`pill pill-${h.hasPassword ? 'success' : 'neutral'}`}>{h.hasPassword ? 'Can sign in' : 'Email only'}</span>
                  <span className="people-actions">
                    <button
                      type="button"
                      className="btn btn-primary btn-small"
                      disabled={!!busy || !projects.data}
                      onClick={() => {
                        setProjectsFor(h.id);
                        setChosen(new Set(h.projectIds));
                        setPwFor(undefined);
                      }}
                    >
                      Projects
                    </button>
                    <button
                      type="button"
                      className="btn btn-secondary btn-small"
                      disabled={!!busy}
                      onClick={() => {
                        setPwFor(h.id);
                        setProjectsFor(undefined);
                        setNewPw('');
                      }}
                    >
                      {h.hasPassword ? 'Reset password' : 'Set password'}
                    </button>
                    <button type="button" className="btn btn-danger btn-small" disabled={!!busy} onClick={() => remove(h)}>
                      {busy === `remove-${h.id}` ? 'Removing…' : 'Remove'}
                    </button>
                  </span>
                </div>
                {projectsFor === h.id ? (
                  <div className="people-projects">
                    <ul className="checklist" aria-label={`Projects of ${h.name}`}>
                      {(projects.data ?? []).map((p) => (
                        <li key={p.id}>
                          <label>
                            <input
                              type="checkbox"
                              checked={chosen.has(p.id)}
                              onChange={() =>
                                setChosen((c) => {
                                  const next = new Set(c);
                                  if (!next.delete(p.id)) next.add(p.id);
                                  return next;
                                })
                              }
                            />
                            <span className="checklist-name">{p.name}</span>
                          </label>
                        </li>
                      ))}
                    </ul>
                    <div className="settings-actions">
                      <button type="button" className="btn btn-primary" disabled={!!busy} onClick={() => saveProjects(h)}>
                        {busy === `projects-${h.id}` ? 'Saving…' : 'Save projects'}
                      </button>
                      <button type="button" className="btn btn-ghost" disabled={!!busy} onClick={() => setProjectsFor(undefined)}>
                        Cancel
                      </button>
                    </div>
                  </div>
                ) : null}
                {pwFor === h.id ? (
                  <form
                    className="people-password"
                    onSubmit={(e) => {
                      e.preventDefault();
                      void savePassword(h);
                    }}
                  >
                    <input
                      className="input"
                      type="password"
                      autoComplete="new-password"
                      aria-label={`New password for ${h.name}`}
                      placeholder="New password, 8+ characters"
                      value={newPw}
                      onChange={(e) => setNewPw(e.target.value)}
                      autoFocus
                    />
                    <button className="btn btn-primary" type="submit" disabled={!!busy || newPw.length < 8}>
                      {busy === `pw-${h.id}` ? 'Saving…' : 'Save'}
                    </button>
                    <button className="btn btn-ghost" type="button" disabled={!!busy} onClick={() => setPwFor(undefined)}>
                      Cancel
                    </button>
                  </form>
                ) : null}
              </li>
            ))}
          </ul>
        ) : (
          <p className="settings-empty">No sales managers yet. Admins can still approve registrations and leads on the Approvals page.</p>
        )}
      </div>

      <form className="settings-form settings-extra" onSubmit={add} noValidate>
        <h3>Add a sales manager</h3>
        <div className="settings-row">
          <label className="field">
            Name
            <input className="input" value={name} onChange={(e) => setName(e.target.value)} maxLength={200} />
          </label>
          <label className="field">
            Email
            <input className="input" type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="name@ambujaneotia.com" />
          </label>
          <label className="field">
            Portal password (optional)
            <input
              className="input"
              type="password"
              autoComplete="new-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="8+ characters"
            />
          </label>
        </div>
        <div className="settings-actions">
          <button
            className="btn btn-primary"
            type="submit"
            disabled={!!busy || name.trim().length < 2 || !email.includes('@') || (password.length > 0 && password.length < 8)}
          >
            {busy === 'add' ? 'Adding…' : 'Add sales manager'}
          </button>
        </div>
      </form>
    </SettingsSection>
  );
}

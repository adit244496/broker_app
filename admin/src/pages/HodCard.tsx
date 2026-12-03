import { useEffect, useState, type FormEvent } from 'react';
import { Link } from 'react-router';
import { settingsApi } from '@/api/services';
import { Notice, SettingsSection, type NoticeMessage, type SectionStatus } from '@/components/settings';
import { ErrorState, Loading } from '@/components/ui';
import { useAsync } from '@/hooks/useAsync';
import type { Hod } from '@/types';
import { formatDate } from '@/utils/format';

/** HODs get an email with Approve / Deny buttons for every new broker registration, and for the leads of their projects. */
export function HodCard({ emailReady, onStatus }: { emailReady: boolean; onStatus: (s: SectionStatus) => void }) {
  const hods = useAsync(() => settingsApi.listHods());
  const [list, setList] = useState<Hod[]>();
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  // The HOD whose password is being set, and the new password.
  const [pwFor, setPwFor] = useState<number>();
  const [newPw, setNewPw] = useState('');
  const [busy, setBusy] = useState<string>();
  const [notice, setNotice] = useState<NoticeMessage>();
  const rows = list ?? hods.data ?? [];
  const loaded = !!hods.data;
  const count = rows.length;

  useEffect(() => {
    if (loaded) onStatus({ label: count ? String(count) : 'None', tone: 'neutral' });
  }, [loaded, count, onStatus]);

  const add = async (e: FormEvent) => {
    e.preventDefault();
    setBusy('add');
    setNotice(undefined);
    try {
      const hod = await settingsApi.addHod(name.trim(), email.trim(), password || undefined);
      setList([...rows.filter((h) => h.id !== hod.id), hod].sort((a, b) => a.name.localeCompare(b.name)));
      setName('');
      setEmail('');
      setPassword('');
      setNotice({
        kind: 'success',
        text: hod.hasPassword
          ? `${hod.name} will be emailed about new registrations, and can sign in to the portal with ${hod.email}.`
          : `${hod.name} will be emailed about new registrations. For leads, choose their projects under Projects → Approvers.`,
      });
    } catch (err) {
      setNotice({ kind: 'error', text: (err as Error).message });
    } finally {
      setBusy(undefined);
    }
  };

  const savePassword = async (hod: Hod) => {
    setBusy(`pw-${hod.id}`);
    setNotice(undefined);
    try {
      await settingsApi.setHodPassword(hod.id, newPw);
      setList(rows.map((h) => (h.id === hod.id ? { ...h, hasPassword: true } : h)));
      setPwFor(undefined);
      setNewPw('');
      setNotice({
        kind: 'success',
        text: `${hod.name} can now sign in with ${hod.email} and this password. Share it with them securely; they can change it under “Change password”.`,
      });
    } catch (err) {
      setNotice({ kind: 'error', text: (err as Error).message });
    } finally {
      setBusy(undefined);
    }
  };

  const remove = async (hod: Hod) => {
    if (!window.confirm(`Remove ${hod.name}? Their unused Approve/Deny links will stop working.`)) return;
    setBusy(`remove-${hod.id}`);
    setNotice(undefined);
    try {
      await settingsApi.removeHod(hod.id);
      setList(rows.filter((h) => h.id !== hod.id));
    } catch (err) {
      setNotice({ kind: 'error', text: (err as Error).message });
    } finally {
      setBusy(undefined);
    }
  };

  return (
    <SettingsSection
      title="HOD approvers"
      description="HODs approve every new broker registration, and the leads of the projects they’re chosen for (Projects → Approvers). Admins can too, and the first decision counts. They get an email with Approve and Reject buttons, and can also sign in to this portal if you set a password."
    >
      <div className="settings-form">
        {!emailReady ? (
          <div className="alert alert-warning" role="status" style={{ margin: 0 }}>
            HODs won’t receive approval emails until you <Link to="/settings/email">set up email</Link>.
          </div>
        ) : null}
        <Notice notice={notice} />

        {hods.error && !hods.data ? (
          <ErrorState message={hods.error} onRetry={hods.reload} />
        ) : !hods.data ? (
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
                  </div>
                  <span className={`pill pill-${h.hasPassword ? 'success' : 'neutral'}`}>{h.hasPassword ? 'Can sign in' : 'Email only'}</span>
                  <span className="people-actions">
                    <button
                      type="button"
                      className="btn btn-secondary btn-small"
                      disabled={!!busy}
                      onClick={() => {
                        setPwFor(h.id);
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
          <p className="settings-empty">No HODs yet. An admin can still approve registrations on the Approvals page.</p>
        )}
      </div>

      <form className="settings-form settings-extra" onSubmit={add} noValidate>
        <h3>Add an HOD</h3>
        <div className="settings-row">
          <label className="field">
            Name
            <input className="input" value={name} onChange={(e) => setName(e.target.value)} maxLength={200} />
          </label>
          <label className="field">
            Email
            <input className="input" type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="hod@ambujaneotia.com" />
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
            {busy === 'add' ? 'Adding…' : 'Add HOD'}
          </button>
        </div>
      </form>
    </SettingsSection>
  );
}

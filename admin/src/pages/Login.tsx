import { useState, type FormEvent } from 'react';
import { Navigate, useLocation, useNavigate } from 'react-router';
import { env } from '@/api/client';
import { MOCK_ADMIN } from '@/api/mock';
import { useAuth } from '@/auth';
import { Icon } from '@/components/icons';

export function LoginPage() {
  const { user, signIn } = useAuth();
  const navigate = useNavigate();
  const from = (useLocation().state as { from?: string } | null)?.from ?? '/';
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState(false);

  if (user) return <Navigate to={from} replace />;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!email.trim() || !password) return setError('Enter your email and password.');
    setError(undefined);
    setBusy(true);
    try {
      await signIn(email, password);
      navigate(from, { replace: true });
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  };

  return (
    <div className="login">
      <div className="login-card">
        <div className="login-brand">
          <img src={`${import.meta.env.BASE_URL}logo.png`} alt="Ambuja Neotia" />
          <div className="login-pitch">
            <h2>Channel Partner Portal</h2>
            <p>Review registrations and leads, follow every project’s pipeline, and keep brokers up to date.</p>
            <ul>
              <li>
                <Icon name="approvals" /> Approve partners and leads in one place
              </li>
              <li>
                <Icon name="overview" /> Live figures from Salesforce
              </li>
              <li>
                <Icon name="shield" /> Admins, HODs and sales managers, each with their own view
              </li>
            </ul>
          </div>
        </div>
        <form className="login-form" onSubmit={submit} noValidate>
          <div>
            <h1>Welcome back</h1>
            <p className="login-sub">Sign in with your work email.</p>
          </div>
          {error ? (
            <div className="alert alert-error" role="alert" style={{ margin: 0 }}>
              {error}
            </div>
          ) : null}
          <label className="field">
            Email
            <input
              className="input"
              type="email"
              autoComplete="username"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              autoFocus
            />
          </label>
          <label className="field">
            Password
            <input
              className="input"
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </label>
          <button className="btn btn-primary" type="submit" disabled={busy}>
            {busy ? 'Signing in…' : 'Sign in'}
          </button>
          {env.useMock ? (
            <div className="demo">
              Demo mode · {MOCK_ADMIN.email} / {MOCK_ADMIN.password}
            </div>
          ) : null}
        </form>
      </div>
    </div>
  );
}

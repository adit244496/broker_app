import { useRef, useState, type FormEvent } from 'react';
import { projectApi } from '@/api/services';
import { ErrorState, Loading } from '@/components/ui';
import { useAsync } from '@/hooks/useAsync';
import type { ContentKind, ProjectContent } from '@/types';
import { formatDate, toDateKey } from '@/utils/format';

// Same rules as the backend's app/project_content.py.
const KINDS: { kind: ContentKind; title: string; one: string; help: string; accept: string; limitMb: number }[] = [
  {
    kind: 'scheme',
    title: 'Schemes',
    one: 'scheme',
    help: 'Offers and payment plans. Write the details, attach a PDF or image, or both. With a last day, it disappears from the app afterwards.',
    accept: '.pdf,.png,.jpg,.jpeg,.webp',
    limitMb: 25,
  },
  { kind: 'photo', title: 'Photos', one: 'photo', help: 'PNG, JPG or WebP, up to 10 MB each. You can choose several at once.', accept: '.png,.jpg,.jpeg,.webp', limitMb: 10 },
  {
    kind: 'document',
    title: 'Documents',
    one: 'document',
    help: 'Brochures, price lists, floor plans: PDF, Word, Excel, PowerPoint or images, up to 25 MB each.',
    accept: '.pdf,.docx,.xlsx,.pptx,.png,.jpg,.jpeg,.webp',
    limitMb: 25,
  },
  {
    kind: 'video',
    title: 'Video files',
    one: 'video',
    help: 'MP4 or MOV, up to 50 MB. For longer videos, add a YouTube link under Media instead.',
    accept: '.mp4,.mov',
    limitMb: 50,
  },
];

const size = (bytes?: number | null) => (!bytes ? '' : bytes >= 1048576 ? `${(bytes / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`);

/** Schemes, photos, documents and videos of a project, as brokers see them in the app. Changes show there at once. */
export function ProjectContentEditor({ projectId }: { projectId: string }) {
  const content = useAsync(() => projectApi.listContent(projectId), projectId);
  const [tab, setTab] = useState<ContentKind>('scheme');
  const [busy, setBusy] = useState<string>();
  const [notice, setNotice] = useState<{ kind: 'success' | 'error'; text: string }>();

  if (content.error && !content.data) return <ErrorState message={content.error} onRetry={content.reload} />;
  if (!content.data) return <Loading />;
  const info = KINDS.find((k) => k.kind === tab)!;
  const items = content.data.filter((i) => i.kind === tab);

  const remove = async (item: ProjectContent) => {
    if (!window.confirm(`Remove “${item.title}”? Brokers won't see it any more, and links they shared stop working.`)) return;
    setBusy(item.id);
    setNotice(undefined);
    try {
      await projectApi.removeContent(projectId, item.id);
      setNotice({ kind: 'success', text: `“${item.title}” removed.` });
    } catch (e) {
      setNotice({ kind: 'error', text: (e as Error).message });
    } finally {
      setBusy(undefined);
      content.reload();
    }
  };

  /** One after the other, so one bad file doesn't stop the rest. */
  const add = async (uploads: { title: string; description?: string; validUntil?: string; file?: File }[]) => {
    const failed: string[] = [];
    setNotice(undefined);
    for (const [i, u] of uploads.entries()) {
      setBusy(uploads.length > 1 ? `Uploading ${i + 1} of ${uploads.length}…` : 'Uploading…');
      try {
        if (u.file && u.file.size > info.limitMb * 1024 * 1024) throw new Error(`the limit is ${info.limitMb} MB.`);
        await projectApi.addContent(projectId, { kind: tab, ...u });
      } catch (e) {
        failed.push(`${u.file?.name ?? u.title}: ${(e as Error).message}`);
      }
    }
    setBusy(undefined);
    const ok = uploads.length - failed.length;
    setNotice(
      failed.length
        ? { kind: 'error', text: `${ok ? `${ok} added. ` : ''}Not added: ${failed.join(' ')}` }
        : { kind: 'success', text: ok === 1 ? `The ${info.one} is now in the app.` : `${ok} ${info.one}s are now in the app.` },
    );
    content.reload();
    return !failed.length;
  };

  return (
    <div className="project-content">
      <div className="content-tabs" role="tablist" aria-label="Project content">
        {KINDS.map((k) => (
          <button key={k.kind} type="button" role="tab" aria-selected={tab === k.kind} className={tab === k.kind ? 'active' : ''} disabled={!!busy} onClick={() => setTab(k.kind)}>
            {k.title} ({content.data!.filter((i) => i.kind === k.kind).length})
          </button>
        ))}
      </div>
      <p className="field-help">{info.help}</p>
      {notice ? (
        <div className={`alert alert-${notice.kind}`} role={notice.kind === 'error' ? 'alert' : 'status'}>
          {notice.text}
        </div>
      ) : null}

      <AddForm key={tab} info={info} busy={busy} onAdd={add} />

      {items.length ? (
        <ul className={tab === 'photo' ? 'content-photos' : 'content-list'}>
          {items.map((i) => (
            <li key={i.id} className={i.expired ? 'expired' : ''}>
              {tab === 'photo' && i.url ? <img src={i.url} alt="" loading="lazy" /> : null}
              <div>
                {i.url ? (
                  <a href={i.url} target="_blank" rel="noreferrer">
                    {i.title}
                  </a>
                ) : (
                  <strong>{i.title}</strong>
                )}
                {i.description ? <p>{i.description}</p> : null}
                <span className="sub">
                  {[
                    i.validUntil && (i.expired ? `Ended ${formatDate(i.validUntil)}, hidden from brokers` : `Until ${formatDate(i.validUntil)}`),
                    i.extension?.toUpperCase(),
                    size(i.size),
                    `added ${formatDate(i.createdAt)}${i.createdBy ? ` by ${i.createdBy}` : ''}`,
                  ]
                    .filter(Boolean)
                    .join(' · ')}
                </span>
              </div>
              <button type="button" className="btn btn-ghost btn-small" disabled={!!busy} onClick={() => remove(i)} aria-label={`Remove ${i.title}`}>
                {busy === i.id ? 'Removing…' : 'Remove'}
              </button>
            </li>
          ))}
        </ul>
      ) : (
        <p className="muted">No {info.title.toLowerCase()} yet.</p>
      )}
    </div>
  );
}

function AddForm({
  info,
  busy,
  onAdd,
}: {
  info: (typeof KINDS)[number];
  busy?: string;
  onAdd: (uploads: { title: string; description?: string; validUntil?: string; file?: File }[]) => Promise<boolean>;
}) {
  const scheme = info.kind === 'scheme';
  const several = !scheme;
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [validUntil, setValidUntil] = useState('');
  const [files, setFiles] = useState<File[]>([]);
  const input = useRef<HTMLInputElement>(null);
  const ready = scheme ? !!title.trim() && (!!description.trim() || files.length > 0) : files.length > 0;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const uploads = scheme
      ? [{ title, description, validUntil, file: files[0] }]
      : // A title only makes sense for one file; several keep their file names.
        files.map((file) => ({ title: files.length === 1 ? title : '', file }));
    if (await onAdd(uploads)) {
      setTitle('');
      setDescription('');
      setValidUntil('');
      setFiles([]);
      if (input.current) input.current.value = '';
    }
  };

  return (
    <form className="content-add" onSubmit={submit}>
      {files.length <= 1 ? (
        <label className="field">
          {scheme ? 'Title' : 'Title (optional, otherwise the file name)'}
          <input className="input" value={title} maxLength={150} onChange={(e) => setTitle(e.target.value)} placeholder={scheme ? 'e.g. Festive offer' : ''} />
        </label>
      ) : null}
      {scheme ? (
        <>
          <label className="field content-wide">
            Details
            <textarea value={description} maxLength={2000} onChange={(e) => setDescription(e.target.value)} placeholder="What brokers should tell their customers" />
          </label>
          <label className="field">
            Last day (optional)
            <input className="input" type="date" min={toDateKey(new Date())} value={validUntil} onChange={(e) => setValidUntil(e.target.value)} />
          </label>
        </>
      ) : null}
      <label className="field">
        {scheme ? 'File (optional)' : several ? `Choose ${info.title.toLowerCase()}` : 'File'}
        <input ref={input} type="file" accept={info.accept} multiple={several} onChange={(e) => setFiles([...(e.target.files ?? [])])} />
      </label>
      <button className="btn btn-primary" type="submit" disabled={!ready || !!busy}>
        {busy?.startsWith('Uploading') ? busy : `Add ${files.length > 1 ? `${files.length} ${info.one}s` : info.one}`}
      </button>
    </form>
  );
}

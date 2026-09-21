'use client';

import { useEffect, useRef, useState, type FormEvent } from 'react';

import { Button } from '@/components/ui/button';
import { Field } from '@/components/ui/field';
import { api, errorMessage } from '@/lib/api';
import { useAuth, useRequireAuth } from '@/lib/auth';
import { LanguageSelect } from '@/components/ui/language-select';
import { useT } from '@/lib/i18n';

interface Profile {
  id: string;
  display_name: string;
  avatar_url: string | null;
  status_text: string | null;
  preferred_language: string;
  email: string | null;
  name_variants: string[];
}

export default function ProfilePage() {
  const { status } = useRequireAuth();
  const { signOut, updateUser } = useAuth();
  const t = useT();

  const [profile, setProfile] = useState<Profile | null>(null);
  const [displayName, setDisplayName] = useState('');
  const [statusText, setStatusText] = useState('');
  const [language, setLanguage] = useState('en-IN');
  const [variants, setVariants] = useState('');

  const [saving, setSaving] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (status !== 'authenticated') return;
    void (async () => {
      const { data, error: failure } = await api.GET('/v1/users/me');
      if (failure || !data) {
        setError(errorMessage(failure, 'Could not load your profile.'));
        return;
      }
      const loaded = data as unknown as Profile;
      setProfile(loaded);
      setDisplayName(loaded.display_name);
      setStatusText(loaded.status_text ?? '');
      setLanguage(loaded.preferred_language);
      // The display name is always the first variant and is not separately
      // editable here, so it is excluded from the field.
      setVariants(loaded.name_variants.filter((v) => v !== loaded.display_name).join(', '));
    })();
  }, [status]);

  async function handleSave(event: FormEvent) {
    event.preventDefault();
    setSaving(true);
    setError(null);
    setNotice(null);

    const parsedVariants = variants
      .split(',')
      .map((value) => value.trim())
      .filter(Boolean);

    const { data, error: failure } = await api.PATCH('/v1/users/me', {
      body: {
        display_name: displayName,
        status_text: statusText,
        preferred_language: language,
        name_variants: parsedVariants,
      },
    });

    setSaving(false);
    if (failure || !data) {
      setError(errorMessage(failure, 'Could not save your changes.'));
      return;
    }

    const saved = data as unknown as Profile;
    setProfile(saved);
    setVariants(saved.name_variants.filter((v) => v !== saved.display_name).join(', '));
    updateUser({ display_name: saved.display_name, preferred_language: saved.preferred_language });
    setNotice(t('profile.saved'));
  }

  async function handleAvatar(file: File) {
    setUploading(true);
    setError(null);
    setNotice(null);

    try {
      // 1. Ask the API for a ticket. The API never sees the bytes.
      const ticket = await api.POST('/v1/users/me/avatar', {
        body: { mime_type: file.type, size_bytes: file.size },
      });
      if (ticket.error || !ticket.data) {
        throw new Error(errorMessage(ticket.error, 'That image was not accepted.'));
      }

      // 2. POST the file straight to object storage.
      const form = new FormData();
      for (const [key, value] of Object.entries(ticket.data.fields)) {
        form.append(key, value as string);
      }
      form.append('file', file);

      const upload = await fetch(ticket.data.upload_url, { method: 'POST', body: form });
      if (!upload.ok) throw new Error('The upload did not complete. Try again.');

      // 3. Tell the API which key landed, so it can attach it to the profile.
      const confirmed = await api.PUT('/v1/users/me/avatar', {
        body: { storage_key: ticket.data.storage_key },
      });
      if (confirmed.error || !confirmed.data) {
        throw new Error(errorMessage(confirmed.error, 'Could not set the avatar.'));
      }

      const saved = confirmed.data as unknown as Profile;
      setProfile(saved);
      updateUser({ avatar_url: saved.avatar_url });
      setNotice('Photo updated.');
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not upload that image.');
    } finally {
      setUploading(false);
      if (fileInput.current) fileInput.current.value = '';
    }
  }

  if (status === 'loading' || (status === 'authenticated' && !profile)) {
    return <ProfileSkeleton />;
  }
  if (!profile) return null;

  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-2xl flex-col gap-8 px-6 py-12">
      <header className="flex items-start justify-between gap-4">
        <div className="flex flex-col gap-1.5">
          <p className="font-mono text-[11px] uppercase tracking-[0.14em] text-accent-ink">
            {t('profile.title')}
          </p>
          <h1 className="text-[28px] font-bold tracking-tight text-ink">{profile.display_name}</h1>
          <p className="text-[14px] text-ink-soft">{profile.email}</p>
        </div>
        <Button variant="ghost" onClick={() => void signOut()}>
          {t('profile.signOut')}
        </Button>
      </header>

      <section className="flex items-center gap-5 rounded-xl border border-rule bg-surface p-5">
        <Avatar url={profile.avatar_url} name={profile.display_name} />
        <div className="flex flex-col items-start gap-2">
          <p className="text-[14px] text-ink-mid">JPEG, PNG or WebP, up to 5&nbsp;MB.</p>
          <input
            ref={fileInput}
            type="file"
            accept="image/jpeg,image/png,image/webp"
            className="sr-only"
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (file) void handleAvatar(file);
            }}
          />
          <Button
            variant="secondary"
            loading={uploading}
            onClick={() => fileInput.current?.click()}
          >
            {uploading ? 'Uploading' : profile.avatar_url ? 'Change photo' : 'Add a photo'}
          </Button>
        </div>
      </section>

      <form onSubmit={handleSave} className="flex flex-col gap-1">
        <Field
          label={t('profile.displayName')}
          value={displayName}
          onChange={(event) => setDisplayName(event.target.value)}
          required
        />
        <Field
          label={t('profile.status')}
          placeholder="What you're up to"
          maxLength={255}
          value={statusText}
          onChange={(event) => setStatusText(event.target.value)}
        />
        <LanguageSelect
          label={t('profile.language')}
          hint={t('profile.languageHint')}
          value={language}
          onChange={setLanguage}
        />
        <Field
          label={t('profile.nameVariants')}
          placeholder="Abhi, అభిలాష్"
          hint={t('profile.nameVariantsHint')}
          value={variants}
          onChange={(event) => setVariants(event.target.value)}
        />

        {error && (
          <div
            role="alert"
            className="mb-3 rounded-lg border border-danger bg-danger-wash px-3.5 py-2.5 text-[13.5px] text-danger"
          >
            {error}
          </div>
        )}

        <div className="flex items-center gap-3">
          <Button type="submit" loading={saving}>
            {saving ? t('profile.saving') : t('profile.save')}
          </Button>
          <span aria-live="polite" className="text-[13.5px] text-success">
            {notice}
          </span>
        </div>
      </form>

      <ChangePassword />
    </main>
  );
}

/**
 * Changing your own password.
 *
 * The current one is asked for even though you are already signed in: an
 * unattended browser is the ordinary way a session ends up in the wrong
 * hands, and that question is what stops it becoming permanent.
 *
 * Succeeding signs you out, here and everywhere else. That is the point —
 * a password change that leaves the old sessions alive has not changed
 * anything that matters.
 */
function ChangePassword() {
  const { signOut } = useAuth();
  const [open, setOpen] = useState(false);
  const [current, setCurrent] = useState('');
  const [next, setNext] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [working, setWorking] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    setWorking(true);

    const result = await api.POST('/v1/auth/password/change', {
      body: { current_password: current, new_password: next },
    });
    if (result.error) {
      setError(errorMessage(result.error, 'Could not change your password.'));
      setWorking(false);
      return;
    }
    // The session this was made from is gone too, so there is nothing to
    // stay on this page for.
    await signOut();
  }

  if (!open) {
    return (
      <div className="flex items-center justify-between rounded-xl border border-rule bg-surface p-5">
        <div className="flex flex-col gap-0.5">
          <span className="text-[14px] font-semibold text-ink">Password</span>
          <span className="text-[13px] text-ink-soft">
            Changing it signs you out of every device.
          </span>
        </div>
        <Button variant="secondary" onClick={() => setOpen(true)}>
          Change
        </Button>
      </div>
    );
  }

  return (
    <form
      onSubmit={submit}
      noValidate
      className="flex flex-col gap-1 rounded-xl border border-rule bg-surface p-5"
    >
      <Field
        label="Current password"
        type="password"
        name="current-password"
        autoComplete="current-password"
        required
        value={current}
        onChange={(event) => setCurrent(event.target.value)}
      />
      <Field
        label="New password"
        type="password"
        name="new-password"
        autoComplete="new-password"
        placeholder="At least 8 characters"
        required
        minLength={8}
        value={next}
        onChange={(event) => setNext(event.target.value)}
      />

      {error && (
        <div
          role="alert"
          className="mb-3 rounded-lg border border-danger bg-danger-wash px-3.5 py-2.5 text-[13.5px] text-danger"
        >
          {error}
        </div>
      )}

      <div className="flex items-center gap-3">
        <Button type="submit" loading={working} disabled={next.length < 8 || !current}>
          {working ? 'Changing' : 'Change password'}
        </Button>
        <button
          type="button"
          onClick={() => {
            setOpen(false);
            setError(null);
            setCurrent('');
            setNext('');
          }}
          className="text-[13.5px] text-ink-soft transition-colors hover:text-ink"
        >
          Cancel
        </button>
      </div>
    </form>
  );
}

function Avatar({ url, name }: { url: string | null; name: string }) {
  if (url) {
    return (
      // eslint-disable-next-line @next/next/no-img-element
      <img
        src={url}
        alt=""
        className="size-20 shrink-0 rounded-full border border-rule object-cover"
      />
    );
  }
  return (
    <div
      aria-hidden
      className="flex size-20 shrink-0 items-center justify-center rounded-full bg-accent-wash text-2xl font-semibold text-accent-ink"
    >
      {name.trim().charAt(0).toUpperCase() || '?'}
    </div>
  );
}

function ProfileSkeleton() {
  return (
    <main
      aria-busy="true"
      className="mx-auto flex min-h-dvh w-full max-w-2xl flex-col gap-8 px-6 py-12"
    >
      <div className="h-16 w-56 animate-pulse rounded-lg bg-surface-raised" />
      <div className="h-32 animate-pulse rounded-xl bg-surface-raised" />
      <div className="flex flex-col gap-4">
        {[0, 1, 2, 3].map((i) => (
          <div key={i} className="h-16 animate-pulse rounded-lg bg-surface-raised" />
        ))}
      </div>
    </main>
  );
}

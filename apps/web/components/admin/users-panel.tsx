'use client';

/**
 * Finding and editing people.
 *
 * One search box over name, email, phone and department, because an
 * administrator looking for somebody has whichever handle they happen to
 * have. Filters narrow rather than replace it.
 *
 * Editing opens a drawer rather than a separate page: the list is the
 * context — you almost always want to change one field and go back to it.
 */

import { useCallback, useEffect, useMemo, useState } from 'react';

import { Button } from '@/components/ui/button';
import {
  createResetLink,
  createTemporaryPassword,
  getAssignableRoles,
  isPrivileged,
  listUsers,
  roleLabel,
  updateUser,
  type AdminUser,
} from '@/lib/admin';

const PAGE_SIZE = 25;

export function UsersPanel({ currentUserId }: { currentUserId: string }) {
  const [search, setSearch] = useState('');
  const [role, setRole] = useState('');
  const [department, setDepartment] = useState('');
  const [activeOnly, setActiveOnly] = useState<'' | 'true' | 'false'>('');
  const [offset, setOffset] = useState(0);

  const [users, setUsers] = useState<AdminUser[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState<AdminUser | null>(null);
  const [roles, setRoles] = useState<string[]>([]);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const page = await listUsers(
        {
          search,
          role: role || undefined,
          department: department || undefined,
          is_active: activeOnly === '' ? undefined : activeOnly === 'true',
        },
        { limit: PAGE_SIZE, offset },
      );
      setUsers(page.users);
      setTotal(page.total);
      setError(null);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not load users.');
    }
    setLoading(false);
  }, [search, role, department, activeOnly, offset]);

  // Debounced: typing a name should not fire a request per keystroke.
  useEffect(() => {
    const timer = setTimeout(() => void load(), 250);
    return () => clearTimeout(timer);
  }, [load]);

  useEffect(() => {
    void getAssignableRoles()
      .then(setRoles)
      .catch(() => setRoles([]));
  }, []);

  const departments = useMemo(
    () => [...new Set(users.map((u) => u.department).filter(Boolean))] as string[],
    [users],
  );

  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const page = Math.floor(offset / PAGE_SIZE) + 1;

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-col gap-3 rounded-xl border border-rule bg-surface p-4">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-end">
          <label className="flex flex-1 flex-col gap-1.5 text-[13px] font-medium text-ink">
            Search
            <input
              value={search}
              onChange={(event) => {
                setSearch(event.target.value);
                setOffset(0);
              }}
              placeholder="Name, email, phone or department"
              className="rounded-lg border border-rule bg-ground px-3 py-2 text-[14px] font-normal text-ink transition-colors placeholder:text-ink-soft/70 focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/25"
            />
          </label>

          <Select
            label="Role"
            value={role}
            onChange={(value) => {
              setRole(value);
              setOffset(0);
            }}
            options={[['', 'Any role'], ...roles.map((r) => [r, roleLabel(r)] as [string, string])]}
          />
          <Select
            label="Department"
            value={department}
            onChange={(value) => {
              setDepartment(value);
              setOffset(0);
            }}
            options={[['', 'Any department'], ...departments.map((d) => [d, d] as [string, string])]}
          />
          <Select
            label="Status"
            value={activeOnly}
            onChange={(value) => {
              setActiveOnly(value as '' | 'true' | 'false');
              setOffset(0);
            }}
            options={[
              ['', 'Any status'],
              ['true', 'Active'],
              ['false', 'Deactivated'],
            ]}
          />
        </div>
        <p className="text-[12.5px] text-ink-soft">
          {loading ? 'Searching…' : `${total} ${total === 1 ? 'person' : 'people'}`}
        </p>
      </div>

      {error && (
        <p role="alert" className="text-[13.5px] text-danger">
          {error}
        </p>
      )}

      {/* A table on desktop, cards on a phone. The same rows either way. */}
      <div className="overflow-hidden rounded-xl border border-rule bg-surface">
        <div className="hidden grid-cols-[2fr_1.5fr_1fr_1fr_auto] gap-3 border-b border-rule px-4 py-2.5 font-mono text-[10.5px] uppercase tracking-[0.12em] text-ink-soft lg:grid">
          <span>Name</span>
          <span>Contact</span>
          <span>Role</span>
          <span>Department</span>
          <span />
        </div>

        {users.length === 0 && !loading ? (
          <p className="px-4 py-8 text-center text-[13.5px] text-ink-soft">
            Nobody matches that.
          </p>
        ) : (
          users.map((user) => (
            <div
              key={user.id}
              className="flex flex-col gap-2 border-b border-rule px-4 py-3 last:border-b-0 lg:grid lg:grid-cols-[2fr_1.5fr_1fr_1fr_auto] lg:items-center lg:gap-3"
            >
              <div className="flex min-w-0 flex-col">
                <span className="truncate text-[14px] font-medium text-ink">
                  {user.display_name}
                  {user.id === currentUserId && (
                    <span className="ml-2 text-[11.5px] font-normal text-ink-soft">(you)</span>
                  )}
                </span>
                {!user.is_active && (
                  <span className="text-[12px] text-danger">Deactivated</span>
                )}
              </div>

              <div className="flex min-w-0 flex-col text-[12.5px] text-ink-soft">
                <span className="truncate">{user.email ?? '—'}</span>
                {user.phone && <span className="truncate">{user.phone}</span>}
              </div>

              <span
                className={`w-fit rounded-full px-2 py-0.5 text-[12px] ${
                  isPrivileged(user.role)
                    ? 'bg-accent-wash text-accent-ink'
                    : 'border border-rule text-ink-mid'
                }`}
              >
                {roleLabel(user.role)}
              </span>

              <span className="truncate text-[13px] text-ink-mid">{user.department ?? '—'}</span>

              <button
                type="button"
                onClick={() => setEditing(user)}
                className="w-fit rounded-full border border-rule px-3 py-1 text-[12.5px] text-ink-mid transition-colors hover:border-accent hover:text-ink"
              >
                Edit
              </button>
            </div>
          ))
        )}
      </div>

      {pages > 1 && (
        <div className="flex items-center justify-between text-[13px] text-ink-mid">
          <button
            type="button"
            disabled={offset === 0}
            onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
            className="rounded-full border border-rule px-3 py-1.5 transition-colors hover:border-accent disabled:opacity-40"
          >
            Previous
          </button>
          <span className="tabular-nums">
            Page {page} of {pages}
          </span>
          <button
            type="button"
            disabled={page >= pages}
            onClick={() => setOffset(offset + PAGE_SIZE)}
            className="rounded-full border border-rule px-3 py-1.5 transition-colors hover:border-accent disabled:opacity-40"
          >
            Next
          </button>
        </div>
      )}

      {editing && (
        <EditUserDrawer
          user={editing}
          roles={roles}
          isSelf={editing.id === currentUserId}
          onClose={() => setEditing(null)}
          onSaved={(updated) => {
            setUsers((current) => current.map((u) => (u.id === updated.id ? updated : u)));
            setEditing(null);
          }}
        />
      )}
    </div>
  );
}

function Select({
  label,
  value,
  onChange,
  options,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  options: [string, string][];
}) {
  return (
    <label className="flex flex-col gap-1.5 text-[13px] font-medium text-ink">
      {label}
      <select
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className="rounded-lg border border-rule bg-ground px-3 py-2 text-[14px] font-normal text-ink transition-colors focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/25"
      >
        {options.map(([optionValue, optionLabel]) => (
          <option key={optionValue} value={optionValue}>
            {optionLabel}
          </option>
        ))}
      </select>
    </label>
  );
}

/**
 * Editing one person.
 *
 * Role and status are disabled for your own account, because the server
 * refuses those edits anyway — showing the control and then failing would be
 * a worse experience than saying why up front. Everything else about your own
 * account stays editable.
 */
function EditUserDrawer({
  user,
  roles,
  isSelf,
  onClose,
  onSaved,
}: {
  user: AdminUser;
  roles: string[];
  isSelf: boolean;
  onClose: () => void;
  onSaved: (user: AdminUser) => void;
}) {
  const [displayName, setDisplayName] = useState(user.display_name);
  const [email, setEmail] = useState(user.email ?? '');
  const [phone, setPhone] = useState(user.phone ?? '');
  const [role, setRole] = useState(user.role);
  const [department, setDepartment] = useState(user.department ?? '');
  const [isActive, setIsActive] = useState(user.is_active);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  async function save() {
    setSaving(true);
    setError(null);
    try {
      const updated = await updateUser(user.id, {
        display_name: displayName.trim(),
        email: email.trim() || undefined,
        phone: phone.trim() || null,
        // Omitted when unchanged, so an unrelated edit never trips the
        // server's role rules.
        role: role !== user.role ? role : undefined,
        department: department.trim() || null,
        is_active: isActive !== user.is_active ? isActive : undefined,
      });
      onSaved(updated);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not save that change.');
      setSaving(false);
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-end justify-center bg-ink/40 p-0 sm:items-center sm:p-4"
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label={`Edit ${user.display_name}`}
        className="tt-rise flex max-h-[90vh] w-full max-w-[30rem] flex-col gap-4 overflow-y-auto rounded-t-xl border border-rule bg-surface p-6 sm:rounded-xl"
      >
        <div className="flex items-center justify-between">
          <h2 className="text-[18px] font-bold tracking-tight text-ink">Edit user</h2>
          <button
            type="button"
            onClick={onClose}
            className="text-[13px] text-ink-soft transition-colors hover:text-ink"
          >
            Close
          </button>
        </div>

        <TextRow label="Name" value={displayName} onChange={setDisplayName} />
        <TextRow label="Email" value={email} onChange={setEmail} type="email" />
        <TextRow label="Mobile number" value={phone} onChange={setPhone} type="tel" />
        <TextRow label="Department or team" value={department} onChange={setDepartment} />

        <label className="flex flex-col gap-1.5 text-[13px] font-medium text-ink">
          Role
          <select
            value={role}
            disabled={isSelf}
            onChange={(event) => setRole(event.target.value)}
            className="rounded-lg border border-rule bg-ground px-3 py-2 text-[14px] font-normal text-ink transition-colors focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/25 disabled:opacity-50"
          >
            {(roles.length ? roles : [user.role]).map((option) => (
              <option key={option} value={option}>
                {roleLabel(option)}
              </option>
            ))}
          </select>
          <span className="text-[12.5px] font-normal text-ink-soft">
            {isSelf
              ? 'You cannot change your own role. Ask another administrator.'
              : 'Granting Admin gives access to this dashboard.'}
          </span>
        </label>

        <label className="flex items-start gap-2.5 text-[13.5px] text-ink">
          <input
            type="checkbox"
            checked={isActive}
            disabled={isSelf}
            onChange={(event) => setIsActive(event.target.checked)}
            className="mt-0.5 size-4 accent-[var(--color-accent,#B0570C)] disabled:opacity-50"
          />
          <span className="flex flex-col">
            Account is active
            <span className="text-[12.5px] text-ink-soft">
              {isSelf
                ? 'You cannot deactivate your own account.'
                : 'A deactivated account cannot sign in, and is signed out immediately.'}
            </span>
          </span>
        </label>

        {error && (
          <p role="alert" className="text-[13px] text-danger">
            {error}
          </p>
        )}

        <SignInHelp user={user} />

        <div className="flex items-center gap-2">
          <Button onClick={() => void save()} loading={saving} disabled={!displayName.trim()}>
            Save changes
          </Button>
          <button
            type="button"
            onClick={onClose}
            className="rounded-full border border-rule px-4 py-1.5 text-[13px] text-ink-mid transition-colors hover:border-ink-soft hover:text-ink"
          >
            Cancel
          </button>
        </div>
      </div>
    </div>
  );
}

/**
 * Getting somebody back into their account.
 *
 * Two buttons, and they are not equivalent — the link is the one to reach
 * for, so it is first and the temporary password reads as the fallback it
 * is. Neither reveals the old password: what the server stores is an argon2
 * hash, and an administrator can replace a password but never read one.
 *
 * What comes back is shown here and nowhere else. There is no request that
 * can fetch it again, so the copy button matters more than it looks.
 */
function SignInHelp({ user }: { user: AdminUser }) {
  const [issuing, setIssuing] = useState<'link' | 'password' | null>(null);
  const [link, setLink] = useState<string | null>(null);
  const [password, setPassword] = useState<string | null>(null);
  const [revoked, setRevoked] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  async function issue(kind: 'link' | 'password') {
    setIssuing(kind);
    setError(null);
    setCopied(false);
    try {
      if (kind === 'link') {
        const issued = await createResetLink(user.id);
        setLink(issued.url);
        setPassword(null);
      } else {
        const issued = await createTemporaryPassword(user.id);
        setPassword(issued.password);
        setRevoked(issued.sessions_revoked);
        setLink(null);
      }
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not do that.');
    } finally {
      setIssuing(null);
    }
  }

  const secret = link ?? password;

  return (
    <div className="flex flex-col gap-3 rounded-lg border border-rule bg-ground p-4">
      <div className="flex flex-col gap-0.5">
        <h3 className="text-[13px] font-semibold text-ink">Can&rsquo;t sign in</h3>
        <p className="text-[12.5px] text-ink-soft">
          Both of these end every session this account currently has.
        </p>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <Button
          variant="secondary"
          onClick={() => void issue('link')}
          loading={issuing === 'link'}
          disabled={issuing !== null}
        >
          Send a reset link
        </Button>
        <button
          type="button"
          onClick={() => void issue('password')}
          disabled={issuing !== null}
          className="rounded-full border border-rule px-4 py-1.5 text-[13px] text-ink-mid transition-colors hover:border-ink-soft hover:text-ink disabled:opacity-50"
        >
          {issuing === 'password' ? 'Working…' : 'Temporary password'}
        </button>
      </div>

      {secret && (
        <div className="flex flex-col gap-2 rounded-lg border border-accent/30 bg-surface p-3">
          <p className="text-[12.5px] font-medium text-ink">
            {link
              ? 'Give this link to them. Single use, valid for 24 hours.'
              : `Read this to them. Shown once — it cannot be looked up again.`}
          </p>
          <code className="break-all rounded bg-ground px-2 py-1.5 font-mono text-[12.5px] text-ink">
            {secret}
          </code>
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => {
                void navigator.clipboard.writeText(secret).then(() => setCopied(true));
              }}
              className="rounded-full border border-rule px-3 py-1 text-[12.5px] text-ink-mid transition-colors hover:border-ink-soft hover:text-ink"
            >
              {copied ? 'Copied' : 'Copy'}
            </button>
            {password && revoked > 0 && (
              <span className="text-[12px] text-ink-soft">
                {revoked === 1 ? '1 session ended' : `${revoked} sessions ended`}
              </span>
            )}
          </div>
          {link && (
            <p className="text-[12px] text-ink-soft">
              Anyone holding this link can set the password, so send it the way you would send a
              password.
            </p>
          )}
          {password && (
            <p className="text-[12px] text-ink-soft">
              Ask them to change it once they are back in.
            </p>
          )}
        </div>
      )}

      {error && (
        <p role="alert" className="text-[13px] text-danger">
          {error}
        </p>
      )}
    </div>
  );
}

function TextRow({
  label,
  value,
  onChange,
  type = 'text',
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  type?: string;
}) {
  return (
    <label className="flex flex-col gap-1.5 text-[13px] font-medium text-ink">
      {label}
      <input
        type={type}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className="rounded-lg border border-rule bg-ground px-3 py-2 text-[14px] font-normal text-ink transition-colors focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/25"
      />
    </label>
  );
}

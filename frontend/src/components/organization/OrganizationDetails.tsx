"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { LogOut } from "lucide-react";
import { organizationApi } from "@/api/organizations";
import { MemberManagement } from "@/components/organization/MemberManagement";
import { OrganizationSettings } from "@/components/organization/OrganizationSettings";
import { OwnershipPanel } from "@/components/organization/OwnershipPanel";
import { orgRoleLabel } from "@/lib/orgRoles";
import type { Member, OrganizationDetail } from "@/types/organization";

const message = (err: unknown, fallback: string) => (err instanceof Error ? err.message : fallback);

interface Confirmation {
  title: string;
  body: React.ReactNode;
  label: string;
  run: () => void;
}

export default function OrganizationDetails({ id }: { id: string }) {
  const router = useRouter();
  const [organization, setOrganization] = useState<OrganizationDetail | null>(null);
  const [failure, setFailure] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ kind: "success" | "error"; text: string } | null>(null);
  const [confirmation, setConfirmation] = useState<Confirmation | null>(null);
  const dialog = useRef<HTMLDialogElement>(null);

  const load = useCallback(async () => {
    try {
      setOrganization(await organizationApi.get(id));
      setFailure("");
    } catch (err) {
      setFailure(message(err, "Could not load the organization."));
    }
  }, [id]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- loading data once the page is open
    load();
  }, [load]);

  // Runs a change, then shows the organization again so the page says what is now true.
  const act = (work: () => Promise<void>, fallback: string, done?: string) => {
    setBusy(true);
    setNotice(null);
    work()
      .then(async () => {
        await load();
        if (done) setNotice({ kind: "success", text: done });
      })
      .catch((err) => setNotice({ kind: "error", text: message(err, fallback) }))
      .finally(() => setBusy(false));
  };

  const confirm = (next: Confirmation) => {
    setConfirmation(next);
    dialog.current?.showModal();
  };

  const closeConfirmation = () => dialog.current?.close();

  if (failure && !organization) {
    return (
      <div className="flex flex-col items-start gap-3">
        <div role="alert" className="alert alert-error">
          <span>{failure}</span>
        </div>
        <Link href="/organizations" className="btn btn-ghost">
          Back to organizations
        </Link>
      </div>
    );
  }

  if (!organization) {
    return (
      <div className="flex h-64 items-center justify-center">
        <div className="loading loading-spinner loading-lg text-primary"></div>
      </div>
    );
  }

  const leave = (member: Member, own: boolean) => {
    const target = own ? "the organization" : member.email;
    confirm({
      title: own ? "Leave this organization?" : "Remove this person?",
      body: own ? (
        <>
          You will no longer see <strong>{organization.name}</strong>. Someone who manages people can add you again.
        </>
      ) : (
        <>
          <strong>{target}</strong> will no longer be in <strong>{organization.name}</strong>.
        </>
      ),
      label: own ? "Leave" : "Remove",
      run: () => {
        closeConfirmation();
        if (member.id === null) return;
        const entry = member.id;
        setBusy(true);
        setNotice(null);
        organizationApi
          .removeMember(organization.id, entry)
          .then(async () => {
            if (own) {
              router.push("/organizations");
              return;
            }
            await load();
          })
          .catch((err) => setNotice({ kind: "error", text: message(err, "Could not remove them.") }))
          .finally(() => setBusy(false));
      },
    });
  };

  const remove = () =>
    confirm({
      title: "Delete this organization?",
      body: (
        <>
          <strong>{organization.name}</strong> and its list of people will be removed. This cannot be undone.
        </>
      ),
      label: "Delete",
      run: () => {
        closeConfirmation();
        setBusy(true);
        organizationApi
          .remove(organization.id)
          .then(() => router.push("/organizations"))
          .catch((err) => {
            setNotice({ kind: "error", text: message(err, "Could not delete the organization.") });
            setBusy(false);
          });
      },
    });

  const place = organization.members === null && organization.entry_id !== null ? organization.entry_id : null;

  return (
    <div className="flex flex-col gap-6">
      <div>
        <Link href="/organizations" className="link link-hover text-sm">
          Organizations
        </Link>
        <div className="mt-1 flex flex-wrap items-center gap-3">
          <h1 className="text-3xl font-bold">{organization.name}</h1>
          <span className="badge badge-soft">{orgRoleLabel(organization.role)}</span>
        </div>
        <p className="mt-1 text-sm text-base-content/70">
          Owned by {organization.owner_email}
          {organization.member_count !== null && <> · {organization.member_count} {organization.member_count === 1 ? "person" : "people"}</>}
        </p>
      </div>

      {notice && (
        <div role={notice.kind === "error" ? "alert" : "status"} className={`alert ${notice.kind === "error" ? "alert-error" : "alert-success"}`}>
          <span>{notice.text}</span>
        </div>
      )}

      {organization.transfer.to_me && (
        <div role="status" className="alert alert-warning">
          <span>
            {organization.owner_email} has offered you this organization. If you take it you become its owner, and they stay on as an admin.
          </span>
          <button
            type="button"
            className="btn btn-sm"
            disabled={busy}
            onClick={() => act(async () => void (await organizationApi.accept(organization.id)), "Could not take the organization.", `You now own ${organization.name}.`)}
          >
            Take ownership
          </button>
        </div>
      )}

      <section className="flex flex-col gap-3">
        <h2 className="text-xl font-bold">Settings</h2>
        <OrganizationSettings
          key={`${organization.name}|${organization.description ?? ""}`}
          organization={organization}
          busy={busy}
          onSave={(values) => act(async () => void (await organizationApi.update(organization.id, values)), "Could not save the settings.", "Saved.")}
        />
      </section>

      {organization.members !== null ? (
        <section className="flex flex-col gap-3">
          <h2 className="text-xl font-bold">People</h2>
          <MemberManagement
            organization={organization}
            busy={busy}
            act={(work, fallback) => act(work, fallback)}
            onRemove={leave}
            onError={(text) => setNotice({ kind: "error", text })}
          />
        </section>
      ) : (
        place !== null && (
          <section className="flex flex-col gap-3">
            <h2 className="text-xl font-bold">Your place</h2>
            <p className="text-sm text-base-content/70">
              You are in this organization as {orgRoleLabel(organization.role).toLowerCase()}. Who else is in it is shown to those who manage people.
            </p>
            <div>
              <button type="button" className="btn btn-outline btn-error btn-sm" disabled={busy} onClick={() => leave({ id: place, email: "", role: organization.role, invited_by_email: null, created_at: organization.created_at }, true)}>
                <LogOut className="h-4 w-4" /> Leave
              </button>
            </div>
          </section>
        )
      )}

      {organization.permissions.transfer && (
        <section className="flex flex-col gap-3">
          <h2 className="text-xl font-bold">Ownership</h2>
          <OwnershipPanel organization={organization} busy={busy} act={(work, fallback) => act(work, fallback)} />
        </section>
      )}

      {organization.permissions.delete && (
        <section className="flex flex-col gap-3">
          <h2 className="text-xl font-bold text-error">Delete</h2>
          <p className="text-sm text-base-content/70">Removes the organization and its list of people.</p>
          <div>
            <button type="button" className="btn btn-error btn-outline" disabled={busy} onClick={remove}>
              Delete organization
            </button>
          </div>
        </section>
      )}

      <dialog ref={dialog} className="modal" onClose={() => setConfirmation(null)}>
        <div className="modal-box">
          <h3 className="text-lg font-bold">{confirmation?.title}</h3>
          <p className="py-4">{confirmation?.body}</p>
          <div className="modal-action">
            <button type="button" className="btn btn-ghost" onClick={closeConfirmation}>
              Cancel
            </button>
            <button type="button" className="btn btn-error" onClick={() => confirmation?.run()}>
              {confirmation?.label}
            </button>
          </div>
        </div>
        <form method="dialog" className="modal-backdrop">
          <button aria-label="Close">close</button>
        </form>
      </dialog>
    </div>
  );
}

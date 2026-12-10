-- Organization workflows: a workflow can belong to an organization instead of to one person.
--
-- A workflow is either personal or an organization's, and is one or the other from the day it is made.
-- Belonging to an organization is optional: nothing here asks a user to be in one.
--
-- What an organization workflow shares with a personal one is the namespace it runs in: its DAG, the
-- database connections it uses and the files it reads are the organization's, not the person's who made
-- it, so none of them goes when that person leaves. `namespace_id` is the one id that says whose that is.
--
-- A person's access to one workflow is its own role (owner, editor, executor, analyst, viewer), given
-- workflow by workflow through `workflow_collaborators`, exactly as for a personal workflow. The
-- organization role is not that role; it decides who may make workflows in the organization, who has
-- unconditional access, and what a workflow role can be:
--
--   owner, admin   open every workflow of the organization and do anything to it, delete it included
--   manager        manage who has which role on every workflow of the organization, and read them
--   member         make workflows; reaches another's only through a role given on it
--   viewer         reaches a workflow only through a role, and never as more than a viewer of it
--
-- The person who made a workflow is its owner as far as editing, running and sharing it go, but cannot
-- delete it: they ask for it to be deleted, and an owner or admin of the organization agrees or not.
-- If they leave the organization the workflow stays with it, in the hands of its owner and admins.
--
-- A role on an organization workflow is given only to someone who belongs to the organization, so
-- leaving it ends the access, and being made a viewer of it ends any higher role.

ALTER TABLE public.workflows
    ADD COLUMN IF NOT EXISTS organization_id uuid REFERENCES public.organizations (id) ON DELETE CASCADE,
    -- Set by whoever made the workflow, to ask the organization's owner or an admin to delete it.
    ADD COLUMN IF NOT EXISTS deletion_requested_at timestamptz,
    ADD COLUMN IF NOT EXISTS namespace_id uuid GENERATED ALWAYS AS (coalesce(organization_id, user_id)) STORED;

ALTER TABLE public.workflows
    ADD CONSTRAINT workflows_deletion_requested_only_in_organizations
    CHECK (deletion_requested_at IS NULL OR organization_id IS NOT NULL);

-- Two names that build the same DAG id are the same workflow, within whoever's namespace they are in.
ALTER TABLE public.workflows DROP CONSTRAINT IF EXISTS workflows_user_id_slug_key;
ALTER TABLE public.workflows ADD CONSTRAINT workflows_namespace_id_slug_key UNIQUE (namespace_id, slug);

CREATE INDEX IF NOT EXISTS workflows_organization_id_idx
    ON public.workflows (organization_id) WHERE organization_id IS NOT NULL;

-- Who a workflow belongs to is the client's to say once, when it is made: the owner, the id and the
-- namespace are never theirs to change afterwards.
GRANT INSERT (organization_id) ON public.workflows TO authenticated;
GRANT UPDATE (deletion_requested_at) ON public.workflows TO authenticated;

-- --- what the policies ask --------------------------------------------------------------------
--
-- The helpers are in the schema the other policy helpers are in, and answer a narrow question each
-- about the caller. They take the row's own columns where they can, so a row that has just been
-- inserted is judged without being read back, which the helper's snapshot would not show.

-- The caller's standing on a workflow, for the one question every policy has: what they may do.
--
--   owner     everything: a personal workflow's owner, and an organization's owner or an admin
--   creator   the person who made an organization workflow: everything but deleting it
--   manager   a manager of the organization with no role on the workflow: read it, and manage who has one
--   editor, executor, analyst, viewer   the role they were given on it; never above viewer for a
--             viewer of the organization
--
-- Nothing at all - null - for anyone who has no way in, and for anyone who has left the organization.
CREATE OR REPLACE FUNCTION coetl_access.workflow_standing(target bigint, creator uuid, org uuid)
RETURNS text
LANGUAGE plpgsql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    me uuid := (SELECT auth.uid());
    org_role text;
    given text;
BEGIN
    IF org IS NULL THEN
        IF creator = me THEN
            RETURN 'owner';
        END IF;
        RETURN coetl_access.workflow_role(target);
    END IF;

    org_role := coetl_access.organization_role(org);
    IF org_role IS NULL THEN
        RETURN NULL;
    ELSIF org_role IN ('owner', 'admin') THEN
        RETURN 'owner';
    ELSIF creator = me AND org_role IN ('manager', 'member') THEN
        RETURN 'creator';
    END IF;

    given := coetl_access.workflow_role(target);
    IF given IS NOT NULL THEN
        IF org_role = 'viewer' THEN
            RETURN 'viewer';
        END IF;
        RETURN given;
    END IF;
    IF org_role = 'manager' THEN
        RETURN 'manager';
    END IF;
    RETURN NULL;
END;
$$;

-- Whether the caller may see who has which role on a workflow, and give, change and take them away.
CREATE OR REPLACE FUNCTION coetl_access.may_share_workflow(target bigint)
RETURNS boolean
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
    SELECT coalesce(
        (SELECT coetl_access.workflow_standing(w.id, w.user_id, w.organization_id) IN ('owner', 'creator')
                OR (w.organization_id IS NOT NULL AND coetl_access.organization_role(w.organization_id) = 'manager')
         FROM public.workflows w WHERE w.id = target),
        false
    );
$$;

-- Whether the caller may put files in an organization's folder of the uploads bucket, and read them:
-- the people who may make its workflows. The folder is named by whoever uploads, so it is only a uuid
-- once it has been checked to be one.
CREATE OR REPLACE FUNCTION coetl_access.may_use_organization_uploads(folder text)
RETURNS boolean
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
    SELECT coalesce(
        CASE
            WHEN folder ~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
            THEN coetl_access.organization_role(folder::uuid) IN ('owner', 'admin', 'manager', 'member')
            ELSE false
        END,
        false
    );
$$;

REVOKE ALL ON FUNCTION
    coetl_access.workflow_standing(bigint, uuid, uuid),
    coetl_access.may_share_workflow(bigint),
    coetl_access.may_use_organization_uploads(text)
FROM PUBLIC;
GRANT EXECUTE ON FUNCTION
    coetl_access.workflow_standing(bigint, uuid, uuid),
    coetl_access.may_share_workflow(bigint),
    coetl_access.may_use_organization_uploads(text)
TO authenticated;

-- --- workflows --------------------------------------------------------------------------------

DROP POLICY IF EXISTS "coetl users read their own and shared workflows" ON public.workflows;
DROP POLICY IF EXISTS "coetl people read the workflows they have a way into" ON public.workflows;
CREATE POLICY "coetl people read the workflows they have a way into" ON public.workflows
    FOR SELECT TO authenticated
    USING (coetl_access.workflow_standing(id, user_id, organization_id) IS NOT NULL);

-- A workflow is made by its owner, for themselves or for an organization they may make workflows in.
DROP POLICY IF EXISTS "coetl users add their own workflows" ON public.workflows;
DROP POLICY IF EXISTS "coetl people add personal and organization workflows" ON public.workflows;
CREATE POLICY "coetl people add personal and organization workflows" ON public.workflows
    FOR INSERT TO authenticated
    WITH CHECK (
        user_id = (SELECT auth.uid())
        AND (
            organization_id IS NULL
            OR coetl_access.organization_role(organization_id) IN ('owner', 'admin', 'manager', 'member')
        )
    );

DROP POLICY IF EXISTS "coetl owners editors and executors change workflows" ON public.workflows;
DROP POLICY IF EXISTS "coetl people with a say change workflows" ON public.workflows;
CREATE POLICY "coetl people with a say change workflows" ON public.workflows
    FOR UPDATE TO authenticated
    USING (coetl_access.workflow_standing(id, user_id, organization_id) IN ('owner', 'creator', 'editor', 'executor'))
    WITH CHECK (coetl_access.workflow_standing(id, user_id, organization_id) IN ('owner', 'creator', 'editor', 'executor'));

-- Whoever made a personal workflow can delete it; an organization's is deleted by the organization's
-- owner and admins, and not by the person who made it. The one exception is a workflow left exactly as
-- it was first saved - never edited, never run - which its creator can take back, since that is how a
-- save that failed half-way is undone.
DROP POLICY IF EXISTS "coetl users delete their own workflows" ON public.workflows;
DROP POLICY IF EXISTS "coetl owners delete workflows" ON public.workflows;
DROP POLICY IF EXISTS "coetl owners delete workflows and creators withdraw new ones" ON public.workflows;
CREATE POLICY "coetl owners delete workflows and creators withdraw new ones" ON public.workflows
    FOR DELETE TO authenticated
    USING (
        coetl_access.workflow_standing(id, user_id, organization_id) = 'owner'
        OR (
            coetl_access.workflow_standing(id, user_id, organization_id) = 'creator'
            AND status = 'draft' AND last_run IS NULL AND last_edit = created_at
        )
    );

-- An executor is held to a workflow's parameters, as they are on a personal one.
CREATE OR REPLACE FUNCTION coetl_access.guard_executor_changes()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = ''
AS $$
BEGIN
    -- Only a signed-in executor is held to this: the owner and an editor may change anything, and a
    -- connection with no signed-in user is an administrator's.
    IF (SELECT auth.uid()) IS NOT NULL
        AND coetl_access.workflow_standing(NEW.id, NEW.user_id, NEW.organization_id) = 'executor'
    THEN
        IF NEW.name IS DISTINCT FROM OLD.name
            OR coetl_access.workflow_shape(NEW.definition) IS DISTINCT FROM coetl_access.workflow_shape(OLD.definition)
        THEN
            RAISE EXCEPTION 'An executor can change a workflow''s parameters, not its structure'
                USING ERRCODE = 'insufficient_privilege';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

-- Asking for a workflow to be deleted is the owner's and its creator's to do, and so is withdrawing
-- the request; an editor or an executor can update the row and must not be able to do either. The time
-- it was asked is the database's.
CREATE OR REPLACE FUNCTION coetl_access.guard_deletion_request()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = ''
AS $$
BEGIN
    IF NEW.deletion_requested_at IS NOT DISTINCT FROM OLD.deletion_requested_at
        OR (SELECT auth.uid()) IS NULL
    THEN
        RETURN NEW;
    END IF;

    IF coetl_access.workflow_standing(NEW.id, NEW.user_id, NEW.organization_id) NOT IN ('owner', 'creator') THEN
        RAISE EXCEPTION 'Only the workflow''s creator and the organization''s owner and admins can do that'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF NEW.deletion_requested_at IS NOT NULL THEN
        NEW.deletion_requested_at := now();
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS guard_deletion_request ON public.workflows;
CREATE TRIGGER guard_deletion_request
BEFORE UPDATE ON public.workflows
FOR EACH ROW EXECUTE FUNCTION coetl_access.guard_deletion_request();

-- --- who has a role on a workflow ---------------------------------------------------------------

DROP POLICY IF EXISTS "coetl owners and invitees read sharing" ON public.workflow_collaborators;
CREATE POLICY "coetl owners and invitees read sharing" ON public.workflow_collaborators
    FOR SELECT TO authenticated
    USING (coetl_access.may_share_workflow(workflow_id) OR email = lower((SELECT auth.jwt() ->> 'email')));

DROP POLICY IF EXISTS "coetl owners share their workflows" ON public.workflow_collaborators;
CREATE POLICY "coetl owners share their workflows" ON public.workflow_collaborators
    FOR INSERT TO authenticated
    WITH CHECK (coetl_access.may_share_workflow(workflow_id) AND email <> lower((SELECT auth.jwt() ->> 'email')));

DROP POLICY IF EXISTS "coetl owners change the role they gave" ON public.workflow_collaborators;
CREATE POLICY "coetl owners change the role they gave" ON public.workflow_collaborators
    FOR UPDATE TO authenticated
    USING (coetl_access.may_share_workflow(workflow_id))
    WITH CHECK (coetl_access.may_share_workflow(workflow_id));

DROP POLICY IF EXISTS "coetl owners and invitees end sharing" ON public.workflow_collaborators;
CREATE POLICY "coetl owners and invitees end sharing" ON public.workflow_collaborators
    FOR DELETE TO authenticated
    USING (coetl_access.may_share_workflow(workflow_id) OR email = lower((SELECT auth.jwt() ->> 'email')));

-- A role on an organization's workflow is given to someone who belongs to the organization, and a
-- viewer of the organization is never given more than viewing.
CREATE OR REPLACE FUNCTION coetl_access.check_collaborator()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    org uuid;
    member_role text;
BEGIN
    SELECT w.organization_id INTO org FROM public.workflows w WHERE w.id = NEW.workflow_id;
    IF org IS NULL THEN
        RETURN NEW;
    END IF;

    SELECT m.role INTO member_role
    FROM public.organization_members m
    WHERE m.organization_id = org AND m.email = NEW.email;
    IF member_role IS NULL THEN
        RAISE EXCEPTION 'A workflow of an organization can only be shared with people who belong to it'
            USING ERRCODE = 'check_violation';
    END IF;
    IF member_role = 'viewer' AND NEW.role <> 'viewer' THEN
        RAISE EXCEPTION 'A viewer of the organization can only be a viewer of its workflows'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS check_collaborator ON public.workflow_collaborators;
CREATE TRIGGER check_collaborator
BEFORE INSERT OR UPDATE OF role ON public.workflow_collaborators
FOR EACH ROW EXECUTE FUNCTION coetl_access.check_collaborator();

-- What was given to someone follows their place in the organization: gone when they leave it, and no
-- more than viewing when they are made a viewer. Without this, adding them again later would bring
-- back a role nobody had thought about since. It is other people's rows, so it cannot run as the caller.
CREATE OR REPLACE FUNCTION coetl_access.follow_membership()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        DELETE FROM public.workflow_collaborators c
        USING public.workflows w
        WHERE c.workflow_id = w.id AND w.organization_id = OLD.organization_id AND c.email = OLD.email;
    ELSIF NEW.role = 'viewer' THEN
        UPDATE public.workflow_collaborators c
        SET role = 'viewer'
        FROM public.workflows w
        WHERE c.workflow_id = w.id AND w.organization_id = NEW.organization_id AND c.email = NEW.email
            AND c.role <> 'viewer';
    END IF;
    RETURN NULL;
END;
$$;

DROP TRIGGER IF EXISTS follow_membership ON public.organization_members;
CREATE TRIGGER follow_membership
AFTER DELETE OR UPDATE OF role ON public.organization_members
FOR EACH ROW EXECUTE FUNCTION coetl_access.follow_membership();

-- The check that used to ask whether the caller made the workflow is now one that asks what they may do.
DROP FUNCTION IF EXISTS coetl_access.owns_workflow(bigint);

REVOKE ALL ON FUNCTION coetl_access.check_collaborator(), coetl_access.follow_membership() FROM PUBLIC;

-- --- an organization's uploads ------------------------------------------------------------------
--
-- The files an organization's workflows read are kept under `uploads/<organization id>/`, next to the
-- ones kept under a person's own id, and are the organization's: everyone who may make its workflows
-- may add, replace and read them, and no one else can see them.

DROP POLICY IF EXISTS "coetl organizations add their uploads" ON storage.objects;
CREATE POLICY "coetl organizations add their uploads" ON storage.objects
    FOR INSERT TO authenticated
    WITH CHECK (
        bucket_id = 'user-uploads'
        AND (storage.foldername(name))[1] = 'uploads'
        AND coetl_access.may_use_organization_uploads((storage.foldername(name))[2])
    );

DROP POLICY IF EXISTS "coetl organizations read their uploads" ON storage.objects;
CREATE POLICY "coetl organizations read their uploads" ON storage.objects
    FOR SELECT TO authenticated
    USING (
        bucket_id = 'user-uploads'
        AND (storage.foldername(name))[1] = 'uploads'
        AND coetl_access.may_use_organization_uploads((storage.foldername(name))[2])
    );

DROP POLICY IF EXISTS "coetl organizations replace their uploads" ON storage.objects;
CREATE POLICY "coetl organizations replace their uploads" ON storage.objects
    FOR UPDATE TO authenticated
    USING (
        bucket_id = 'user-uploads'
        AND (storage.foldername(name))[1] = 'uploads'
        AND coetl_access.may_use_organization_uploads((storage.foldername(name))[2])
    )
    WITH CHECK (
        bucket_id = 'user-uploads'
        AND (storage.foldername(name))[1] = 'uploads'
        AND coetl_access.may_use_organization_uploads((storage.foldername(name))[2])
    );

DROP POLICY IF EXISTS "coetl organizations delete their uploads" ON storage.objects;
CREATE POLICY "coetl organizations delete their uploads" ON storage.objects
    FOR DELETE TO authenticated
    USING (
        bucket_id = 'user-uploads'
        AND (storage.foldername(name))[1] = 'uploads'
        AND coetl_access.may_use_organization_uploads((storage.foldername(name))[2])
    );

NOTIFY pgrst, 'reload schema';

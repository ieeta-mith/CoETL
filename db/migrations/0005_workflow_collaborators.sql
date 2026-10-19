-- Sharing a workflow: who else may open it, and as what.
--
-- A collaborator is an email address and a role, not a user id. The address is matched against the
-- one in the caller's own token, which the auth service has confirmed, so no one has to look a
-- person up to share with them - and nothing here, or in the API, says whether an address has an
-- account, which sign-up takes care not to say either. Someone invited before they have an account
-- has access the first time they sign in with that address.
--
-- The API still acts as the signed-in user, so these policies are what decide who can read or change
-- a workflow that is not their own. A collaborator can always read it; only an editor can change its
-- definition; only the owner can delete it, share it or change who it is shared with.

CREATE TABLE IF NOT EXISTS public.workflow_collaborators (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    workflow_id bigint NOT NULL REFERENCES public.workflows (id) ON DELETE CASCADE,
    email text NOT NULL
        CHECK (email = lower(email) AND char_length(email) BETWEEN 3 AND 254 AND email ~ '^[^@[:space:]]+@[^@[:space:]]+\.[^@[:space:]]+$'),
    role text NOT NULL CHECK (role IN ('editor', 'executor', 'analyst', 'viewer')),
    -- Who it was shared by, to say so to the person it was shared with. Display only.
    invited_by_email text NOT NULL CHECK (char_length(invited_by_email) BETWEEN 3 AND 254),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (workflow_id, email)
);

ALTER TABLE public.workflow_collaborators ENABLE ROW LEVEL SECURITY;

-- The policies on each of the two tables look at the other, which Postgres refuses as a loop. These
-- read the tables with their owner's rights instead, and answer one narrow question each about the
-- caller and nothing about anyone else.
--
-- They live in a schema of their own. A policy runs as the person asking, who needs the right to use
-- the schema its functions are in, and `coetl` is closed to everyone but its owner on purpose: the
-- migration runner takes that right away again every time it runs, and it holds the record of what
-- has been applied. This schema is not one the REST API exposes either.
CREATE SCHEMA IF NOT EXISTS coetl_access;
REVOKE ALL ON SCHEMA coetl_access FROM PUBLIC, anon;
GRANT USAGE ON SCHEMA coetl_access TO authenticated;

CREATE OR REPLACE FUNCTION coetl_access.owns_workflow(target bigint)
RETURNS boolean
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
    SELECT EXISTS (
        SELECT 1 FROM public.workflows w
        WHERE w.id = target AND w.user_id = (SELECT auth.uid())
    );
$$;

CREATE OR REPLACE FUNCTION coetl_access.workflow_role(target bigint)
RETURNS text
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
    SELECT c.role FROM public.workflow_collaborators c
    WHERE c.workflow_id = target AND c.email = lower((SELECT auth.jwt() ->> 'email'));
$$;

REVOKE ALL ON FUNCTION coetl_access.owns_workflow(bigint), coetl_access.workflow_role(bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION coetl_access.owns_workflow(bigint), coetl_access.workflow_role(bigint) TO authenticated;

-- Reading: the owner sees everyone it is shared with; a collaborator sees their own entry and no one else's.
REVOKE ALL ON TABLE public.workflow_collaborators FROM anon, authenticated;
GRANT SELECT, DELETE ON public.workflow_collaborators TO authenticated;
GRANT INSERT (workflow_id, email, role, invited_by_email) ON public.workflow_collaborators TO authenticated;
GRANT UPDATE (role) ON public.workflow_collaborators TO authenticated;

DROP POLICY IF EXISTS "coetl owners and invitees read sharing" ON public.workflow_collaborators;
CREATE POLICY "coetl owners and invitees read sharing" ON public.workflow_collaborators
    FOR SELECT TO authenticated
    USING (coetl_access.owns_workflow(workflow_id) OR email = lower((SELECT auth.jwt() ->> 'email')));

DROP POLICY IF EXISTS "coetl owners share their workflows" ON public.workflow_collaborators;
CREATE POLICY "coetl owners share their workflows" ON public.workflow_collaborators
    FOR INSERT TO authenticated
    WITH CHECK (coetl_access.owns_workflow(workflow_id) AND email <> lower((SELECT auth.jwt() ->> 'email')));

DROP POLICY IF EXISTS "coetl owners change the role they gave" ON public.workflow_collaborators;
CREATE POLICY "coetl owners change the role they gave" ON public.workflow_collaborators
    FOR UPDATE TO authenticated
    USING (coetl_access.owns_workflow(workflow_id))
    WITH CHECK (coetl_access.owns_workflow(workflow_id));

-- An owner can take access back, and a collaborator can give up their own.
DROP POLICY IF EXISTS "coetl owners and invitees end sharing" ON public.workflow_collaborators;
CREATE POLICY "coetl owners and invitees end sharing" ON public.workflow_collaborators
    FOR DELETE TO authenticated
    USING (coetl_access.owns_workflow(workflow_id) OR email = lower((SELECT auth.jwt() ->> 'email')));

-- A workflow is not a place to keep a list of people of any length.
CREATE OR REPLACE FUNCTION coetl.limit_collaborators()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = ''
AS $$
BEGIN
    IF (SELECT count(*) FROM public.workflow_collaborators WHERE workflow_id = NEW.workflow_id) >= 50 THEN
        RAISE EXCEPTION 'A workflow can be shared with at most 50 people' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS limit_collaborators ON public.workflow_collaborators;
CREATE TRIGGER limit_collaborators
BEFORE INSERT ON public.workflow_collaborators
FOR EACH ROW EXECUTE FUNCTION coetl.limit_collaborators();

-- The workflows themselves: a collaborator of any role may read one; an editor may also change it.
-- Creating and deleting stay with the owner, and so do the columns that say whose it is.
DROP POLICY IF EXISTS "coetl users read their own workflows" ON public.workflows;
DROP POLICY IF EXISTS "coetl users read their own and shared workflows" ON public.workflows;
CREATE POLICY "coetl users read their own and shared workflows" ON public.workflows
    FOR SELECT TO authenticated
    USING (user_id = (SELECT auth.uid()) OR coetl_access.workflow_role(id) IS NOT NULL);

DROP POLICY IF EXISTS "coetl users change their own workflows" ON public.workflows;
DROP POLICY IF EXISTS "coetl owners and editors change workflows" ON public.workflows;
CREATE POLICY "coetl owners and editors change workflows" ON public.workflows
    FOR UPDATE TO authenticated
    USING (user_id = (SELECT auth.uid()) OR coetl_access.workflow_role(id) = 'editor')
    WITH CHECK (user_id = (SELECT auth.uid()) OR coetl_access.workflow_role(id) = 'editor');

NOTIFY pgrst, 'reload schema';

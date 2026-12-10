-- Workflows: one row per saved workflow, owned by the user who made it.
--
-- `definition` holds the workflow as it was submitted with the database connection details taken
-- out of it, so no host, login or password is stored here. The API reads and writes this table as
-- the signed-in user, with that user's own token, so the policies below - not the code that calls
-- them - are what keep one user's workflows from another.
--
-- A user can also reach this table directly through the REST API with their own token. What they
-- may then do is bounded here too: the columns they can set, and the size and shape of what they
-- store.

CREATE TABLE IF NOT EXISTS public.workflows (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES public.profiles (id) ON DELETE CASCADE,
    -- What the user called it, and the name the DAG is built from: letters, digits and underscores.
    name text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 100),
    slug text NOT NULL CHECK (slug ~ '^[a-z0-9_]{1,100}$'),
    -- The schedule, the start date and the tasks. Bounded, so no one can park a large document here.
    definition jsonb NOT NULL
        CHECK (jsonb_typeof(definition) = 'object' AND octet_length(definition::text) <= 1000000),
    status text NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'queued', 'running', 'success', 'completed', 'failed', 'paused')),
    created_at timestamptz NOT NULL DEFAULT now(),
    last_edit timestamptz NOT NULL DEFAULT now(),
    last_run timestamptz,
    -- Two names that build the same DAG id are the same workflow.
    UNIQUE (user_id, slug)
);

ALTER TABLE public.workflows ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.workflows FROM anon, authenticated;
GRANT SELECT, DELETE ON public.workflows TO authenticated;
-- Only the columns a user chooses. The owner, the id and the creation time are never theirs to set
-- after the row exists, and are not theirs to choose differently from the policy's view of them.
GRANT INSERT (user_id, name, slug, definition) ON public.workflows TO authenticated;
GRANT UPDATE (name, definition, status, last_edit, last_run) ON public.workflows TO authenticated;

DROP POLICY IF EXISTS "coetl users read their own workflows" ON public.workflows;
CREATE POLICY "coetl users read their own workflows" ON public.workflows
    FOR SELECT TO authenticated
    USING (user_id = (SELECT auth.uid()));

DROP POLICY IF EXISTS "coetl users add their own workflows" ON public.workflows;
CREATE POLICY "coetl users add their own workflows" ON public.workflows
    FOR INSERT TO authenticated
    WITH CHECK (user_id = (SELECT auth.uid()));

DROP POLICY IF EXISTS "coetl users change their own workflows" ON public.workflows;
CREATE POLICY "coetl users change their own workflows" ON public.workflows
    FOR UPDATE TO authenticated
    USING (user_id = (SELECT auth.uid()))
    WITH CHECK (user_id = (SELECT auth.uid()));

DROP POLICY IF EXISTS "coetl users delete their own workflows" ON public.workflows;
CREATE POLICY "coetl users delete their own workflows" ON public.workflows
    FOR DELETE TO authenticated
    USING (user_id = (SELECT auth.uid()));

-- A change to a workflow's name or definition is an edit, whoever made it and however.
CREATE OR REPLACE FUNCTION coetl.touch_workflow()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = ''
AS $$
BEGIN
    IF NEW.name IS DISTINCT FROM OLD.name OR NEW.definition IS DISTINCT FROM OLD.definition THEN
        NEW.last_edit = now();
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS touch_workflow ON public.workflows;
CREATE TRIGGER touch_workflow
BEFORE UPDATE ON public.workflows
FOR EACH ROW EXECUTE FUNCTION coetl.touch_workflow();

-- Tell the REST API about the new table without waiting for a restart.
NOTIFY pgrst, 'reload schema';

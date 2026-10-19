-- An executor can modify a workflow's parameters: the values its tasks run with. Not its structure:
-- the tasks, their kinds, their order, how they connect, or what fields each has. They cannot rename it.
--
-- Parameters are saved the way an editor's are, in the workflow's definition, so the database lets an
-- executor update the row. What stops the rest is a guard on the update itself, here and not only in
-- the API, so it holds for anyone who writes to the table with their own token.

-- These are in the schema the policies' helpers are in, which signed-in users may use; `coetl` is not one.

-- What identifies each task apart from the values in its fields: its id, kind, order, dependencies and
-- the names of its fields. Two definitions of one structure have the same shape whatever the values.
CREATE OR REPLACE FUNCTION coetl_access.workflow_shape(definition jsonb)
RETURNS jsonb
LANGUAGE sql
IMMUTABLE
SET search_path = ''
AS $$
    SELECT coalesce(
        jsonb_agg(
            jsonb_build_array(
                t.task -> 'id',
                lower(replace(replace(coalesce(t.task ->> 'type', ''), ' ', '_'), '-', '_')),
                lower(replace(replace(coalesce(t.task ->> 'subtype', ''), ' ', '_'), '-', '_')),
                lower(replace(replace(coalesce(t.task ->> 'content', ''), ' ', '_'), '-', '_')),
                coalesce(t.task -> 'dependencies', '[]'::jsonb),
                coalesce(
                    (SELECT jsonb_agg(c.field -> 'name' ORDER BY c.position)
                     FROM jsonb_array_elements(
                         CASE WHEN jsonb_typeof(t.task -> 'config') = 'array' THEN t.task -> 'config' ELSE '[]'::jsonb END
                     ) WITH ORDINALITY AS c(field, position)),
                    '[]'::jsonb
                )
            )
            ORDER BY t.position
        ),
        '[]'::jsonb
    )
    FROM jsonb_array_elements(
        CASE WHEN jsonb_typeof(definition -> 'tasks') = 'array' THEN definition -> 'tasks' ELSE '[]'::jsonb END
    ) WITH ORDINALITY AS t(task, position);
$$;

CREATE OR REPLACE FUNCTION coetl_access.guard_executor_changes()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = ''
AS $$
BEGIN
    -- Only a signed-in collaborator who is an executor is held to this: the owner and an editor may
    -- change anything, and a connection with no signed-in user is an administrator's.
    IF (SELECT auth.uid()) IS NOT NULL
        AND NEW.user_id <> (SELECT auth.uid())
        AND coetl_access.workflow_role(NEW.id) = 'executor'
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

DROP TRIGGER IF EXISTS guard_executor_changes ON public.workflows;
CREATE TRIGGER guard_executor_changes
BEFORE UPDATE ON public.workflows
FOR EACH ROW EXECUTE FUNCTION coetl_access.guard_executor_changes();

DROP POLICY IF EXISTS "coetl owners and editors change workflows" ON public.workflows;
DROP POLICY IF EXISTS "coetl owners editors and executors change workflows" ON public.workflows;
CREATE POLICY "coetl owners editors and executors change workflows" ON public.workflows
    FOR UPDATE TO authenticated
    USING (user_id = (SELECT auth.uid()) OR coetl_access.workflow_role(id) IN ('editor', 'executor'))
    WITH CHECK (user_id = (SELECT auth.uid()) OR coetl_access.workflow_role(id) IN ('editor', 'executor'));

NOTIFY pgrst, 'reload schema';

-- Organizations: a group of people under one owner, each with a role.
--
-- The owner is an account, the person who made the organization. Everyone else is an email address
-- and a role, the way a collaborator on a workflow is: the address is matched against the one in the
-- caller's own token, which the auth service has confirmed, so no one has to look a person up to add
-- them - and nothing here, or in the API, says whether an address has an account. Someone added
-- before they have an account belongs the first time they sign in with that address.
--
-- The roles are the specification's organization table, mirrored by `api/utils/organization_roles.py`
-- (the API checks it first; these policies are what hold for anyone writing to the tables with their
-- own token):
--
--   owner    everything, and alone: delete the organization, hand it to someone else
--   admin    settings, and add, change and remove admins, managers, members and viewers
--   manager  add, change and remove members and viewers
--   member, viewer   no say over who belongs
--
-- Ownership is handed over in two steps so that nobody has to be looked up: the owner offers it to a
-- member, and that member - who is signed in as themselves, so their account is known - accepts it.
-- The old owner stays on as an admin. The owner is never a row of `organization_members`, so there is
-- always exactly one.

CREATE TABLE IF NOT EXISTS public.organizations (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name text NOT NULL CHECK (char_length(btrim(name)) BETWEEN 1 AND 100),
    description text CHECK (description IS NULL OR char_length(description) <= 500),
    owner_id uuid NOT NULL REFERENCES public.profiles (id) ON DELETE CASCADE,
    -- The owner's address, to show to the people in the organization. Set from the owner's own token,
    -- never by a client.
    owner_email text NOT NULL CHECK (char_length(owner_email) BETWEEN 3 AND 254),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE public.organizations ENABLE ROW LEVEL SECURITY;

CREATE TABLE IF NOT EXISTS public.organization_members (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    organization_id uuid NOT NULL REFERENCES public.organizations (id) ON DELETE CASCADE,
    email text NOT NULL
        CHECK (email = lower(email) AND char_length(email) BETWEEN 3 AND 254 AND email ~ '^[^@[:space:]]+@[^@[:space:]]+\.[^@[:space:]]+$'),
    role text NOT NULL CHECK (role IN ('admin', 'manager', 'member', 'viewer')),
    -- Who added them, to say so to the person added. Set from the caller's own token.
    invited_by_email text NOT NULL CHECK (char_length(invited_by_email) BETWEEN 3 AND 254),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (organization_id, email)
);

ALTER TABLE public.organization_members ENABLE ROW LEVEL SECURITY;

-- The member the organization is offered to, if it is being handed over. Deleting that member takes the
-- offer back with them, so an offer cannot outlive the person it was made to.
ALTER TABLE public.organizations
    ADD COLUMN IF NOT EXISTS transfer_to_member bigint REFERENCES public.organization_members (id) ON DELETE SET NULL;

-- --- what the policies ask --------------------------------------------------------------------
--
-- The policies on each table look at the other, which Postgres refuses as a loop, so these read the
-- tables with their owner's rights and answer one narrow question each about the caller. They are in
-- the schema the workflow policies' helpers are in: signed-in users may use it, the REST API does
-- not expose it, and the migration runner leaves it alone.

-- The caller's role in an organization: 'owner', one of the member roles, or nothing.
CREATE OR REPLACE FUNCTION coetl_access.organization_role(target uuid)
RETURNS text
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
    SELECT coalesce(
        (SELECT 'owner' FROM public.organizations o
         WHERE o.id = target AND o.owner_id = (SELECT auth.uid())),
        (SELECT m.role FROM public.organization_members m
         WHERE m.organization_id = target AND m.email = lower((SELECT auth.jwt() ->> 'email')))
    );
$$;

-- Whether the caller may add, change or remove someone who holds `member_role`. This is the
-- specification's "Invite/Remove Admins / Managers / Members / Viewers" rows, and "Assign Admin Role"
-- with them: whoever can manage admins can make one.
CREATE OR REPLACE FUNCTION coetl_access.may_manage_organization_member(target uuid, member_role text)
RETURNS boolean
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
    SELECT CASE coetl_access.organization_role(target)
        WHEN 'owner' THEN member_role IN ('admin', 'manager', 'member', 'viewer')
        WHEN 'admin' THEN member_role IN ('admin', 'manager', 'member', 'viewer')
        WHEN 'manager' THEN member_role IN ('member', 'viewer')
        ELSE false
    END;
$$;

-- Whether the caller is the member the organization is being offered to.
CREATE OR REPLACE FUNCTION coetl_access.ownership_offered_to_me(target uuid)
RETURNS boolean
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
    SELECT EXISTS (
        SELECT 1
        FROM public.organizations o
        JOIN public.organization_members m ON m.id = o.transfer_to_member AND m.organization_id = o.id
        WHERE o.id = target AND m.email = lower((SELECT auth.jwt() ->> 'email'))
    );
$$;

REVOKE ALL ON FUNCTION
    coetl_access.organization_role(uuid),
    coetl_access.may_manage_organization_member(uuid, text),
    coetl_access.ownership_offered_to_me(uuid)
FROM PUBLIC;
GRANT EXECUTE ON FUNCTION
    coetl_access.organization_role(uuid),
    coetl_access.may_manage_organization_member(uuid, text),
    coetl_access.ownership_offered_to_me(uuid)
TO authenticated;

-- --- organizations ----------------------------------------------------------------------------

REVOKE ALL ON TABLE public.organizations FROM anon, authenticated;
GRANT SELECT, DELETE ON public.organizations TO authenticated;
-- The address the owner is shown under and the time it was changed are set by a trigger, and the id and
-- creation time are never a client's to choose.
GRANT INSERT (name, description, owner_id) ON public.organizations TO authenticated;
GRANT UPDATE (name, description, owner_id, transfer_to_member) ON public.organizations TO authenticated;

-- Anyone in an organization can see it. The owner is named first so a row just inserted is visible to
-- the statement that inserted it, which the helper's snapshot would not show.
DROP POLICY IF EXISTS "coetl people read their organizations" ON public.organizations;
CREATE POLICY "coetl people read their organizations" ON public.organizations
    FOR SELECT TO authenticated
    USING (owner_id = (SELECT auth.uid()) OR coetl_access.organization_role(id) IS NOT NULL);

DROP POLICY IF EXISTS "coetl people make their own organizations" ON public.organizations;
CREATE POLICY "coetl people make their own organizations" ON public.organizations
    FOR INSERT TO authenticated
    WITH CHECK (owner_id = (SELECT auth.uid()));

-- Three people may update the row: the owner, an admin (the name and description), and the member it is
-- being offered to (to take it, which makes the new row theirs). The guard below says which of those
-- changes each of them may make; the policy cannot, because it does not see which columns changed.
DROP POLICY IF EXISTS "coetl owners admins and the next owner change organizations" ON public.organizations;
CREATE POLICY "coetl owners admins and the next owner change organizations" ON public.organizations
    FOR UPDATE TO authenticated
    USING (
        owner_id = (SELECT auth.uid())
        OR coetl_access.organization_role(id) = 'admin'
        OR coetl_access.ownership_offered_to_me(id)
    )
    WITH CHECK (owner_id = (SELECT auth.uid()) OR coetl_access.organization_role(id) = 'admin');

DROP POLICY IF EXISTS "coetl owners delete their organizations" ON public.organizations;
CREATE POLICY "coetl owners delete their organizations" ON public.organizations
    FOR DELETE TO authenticated
    USING (owner_id = (SELECT auth.uid()));

-- Whoever creates an organization owns it, under the address their token confirms.
CREATE OR REPLACE FUNCTION coetl_access.prepare_organization()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = ''
AS $$
BEGIN
    NEW.owner_email := coalesce(lower((SELECT auth.jwt() ->> 'email')), NEW.owner_email);
    NEW.transfer_to_member := NULL;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS prepare_organization ON public.organizations;
CREATE TRIGGER prepare_organization
BEFORE INSERT ON public.organizations
FOR EACH ROW EXECUTE FUNCTION coetl_access.prepare_organization();

-- What each person who may update an organization may change in it.
--
--   settings          the name and description: the owner and an admin
--   the offer         who the organization is offered to: the owner, and only a member of it
--   taking it         the member it is offered to, for themselves and changing nothing else
--
-- A connection with no signed-in user is an administrator's and is not held to this. Neither is a change
-- the database makes itself, such as clearing an offer when the member it was made to is removed: that
-- runs inside another trigger, which no client can arrange.
CREATE OR REPLACE FUNCTION coetl_access.guard_organization_changes()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = ''
AS $$
BEGIN
    IF (SELECT auth.uid()) IS NULL OR pg_trigger_depth() > 1 THEN
        RETURN NEW;
    END IF;

    IF NEW.owner_id IS DISTINCT FROM OLD.owner_id THEN
        IF NOT coetl_access.ownership_offered_to_me(OLD.id)
            OR NEW.owner_id <> (SELECT auth.uid())
            OR NEW.name IS DISTINCT FROM OLD.name
            OR NEW.description IS DISTINCT FROM OLD.description
        THEN
            RAISE EXCEPTION 'An organization can only be taken by the member it was offered to'
                USING ERRCODE = 'insufficient_privilege';
        END IF;
        NEW.owner_email := lower((SELECT auth.jwt() ->> 'email'));
        NEW.transfer_to_member := NULL;
    ELSE
        IF (NEW.name IS DISTINCT FROM OLD.name OR NEW.description IS DISTINCT FROM OLD.description)
            AND coetl_access.organization_role(OLD.id) NOT IN ('owner', 'admin')
        THEN
            RAISE EXCEPTION 'Only the owner and an admin can change the organization''s settings'
                USING ERRCODE = 'insufficient_privilege';
        END IF;

        IF NEW.transfer_to_member IS DISTINCT FROM OLD.transfer_to_member THEN
            IF OLD.owner_id <> (SELECT auth.uid()) THEN
                RAISE EXCEPTION 'Only the owner can hand the organization over'
                    USING ERRCODE = 'insufficient_privilege';
            END IF;
            IF NEW.transfer_to_member IS NOT NULL AND NOT EXISTS (
                SELECT 1 FROM public.organization_members m
                WHERE m.id = NEW.transfer_to_member AND m.organization_id = OLD.id
            ) THEN
                RAISE EXCEPTION 'The new owner has to be a member of the organization'
                    USING ERRCODE = 'check_violation';
            END IF;
        END IF;
    END IF;

    NEW.updated_at := now();
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS guard_organization_changes ON public.organizations;
CREATE TRIGGER guard_organization_changes
BEFORE UPDATE ON public.organizations
FOR EACH ROW EXECUTE FUNCTION coetl_access.guard_organization_changes();

-- Once the new owner has taken it, they are the owner and so no longer a member, and the one who gave it
-- up is an admin. This is the owner's rows as well as the new owner's, so it cannot be done with the
-- caller's own rights.
CREATE OR REPLACE FUNCTION coetl_access.finish_ownership_transfer()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
BEGIN
    DELETE FROM public.organization_members
    WHERE organization_id = NEW.id AND email = NEW.owner_email;

    INSERT INTO public.organization_members (organization_id, email, role, invited_by_email)
    VALUES (NEW.id, OLD.owner_email, 'admin', NEW.owner_email);

    RETURN NULL;
END;
$$;

DROP TRIGGER IF EXISTS finish_ownership_transfer ON public.organizations;
CREATE TRIGGER finish_ownership_transfer
AFTER UPDATE OF owner_id ON public.organizations
FOR EACH ROW
WHEN (OLD.owner_id IS DISTINCT FROM NEW.owner_id)
EXECUTE FUNCTION coetl_access.finish_ownership_transfer();

-- --- members ----------------------------------------------------------------------------------

REVOKE ALL ON TABLE public.organization_members FROM anon, authenticated;
GRANT SELECT, DELETE ON public.organization_members TO authenticated;
GRANT INSERT (organization_id, email, role, invited_by_email) ON public.organization_members TO authenticated;
GRANT UPDATE (role) ON public.organization_members TO authenticated;

-- Those who may manage people see everyone; everyone else sees their own entry and no one else's.
DROP POLICY IF EXISTS "coetl managers and members read membership" ON public.organization_members;
CREATE POLICY "coetl managers and members read membership" ON public.organization_members
    FOR SELECT TO authenticated
    USING (
        email = lower((SELECT auth.jwt() ->> 'email'))
        OR coetl_access.organization_role(organization_id) IN ('owner', 'admin', 'manager')
    );

DROP POLICY IF EXISTS "coetl managers add members" ON public.organization_members;
CREATE POLICY "coetl managers add members" ON public.organization_members
    FOR INSERT TO authenticated
    WITH CHECK (
        coetl_access.may_manage_organization_member(organization_id, role)
        AND email <> lower((SELECT auth.jwt() ->> 'email'))
    );

-- A role can be changed by someone who may manage the role it is and the role it becomes.
DROP POLICY IF EXISTS "coetl managers change roles" ON public.organization_members;
CREATE POLICY "coetl managers change roles" ON public.organization_members
    FOR UPDATE TO authenticated
    USING (coetl_access.may_manage_organization_member(organization_id, role))
    WITH CHECK (coetl_access.may_manage_organization_member(organization_id, role));

-- Someone who may manage a role can remove those who hold it, and anyone can give up their own place.
DROP POLICY IF EXISTS "coetl managers and members end membership" ON public.organization_members;
CREATE POLICY "coetl managers and members end membership" ON public.organization_members
    FOR DELETE TO authenticated
    USING (
        coetl_access.may_manage_organization_member(organization_id, role)
        OR email = lower((SELECT auth.jwt() ->> 'email'))
    );

-- What an entry can say about itself is not the client's to say: it is added by the person whose token it
-- is, the owner is not added as a member of their own organization, and an organization is not a place
-- to keep a list of people of any length.
CREATE OR REPLACE FUNCTION coetl_access.prepare_organization_member()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
BEGIN
    NEW.invited_by_email := coalesce(lower((SELECT auth.jwt() ->> 'email')), NEW.invited_by_email);

    IF NEW.email = (SELECT o.owner_email FROM public.organizations o WHERE o.id = NEW.organization_id) THEN
        RAISE EXCEPTION 'The owner already belongs to the organization' USING ERRCODE = 'check_violation';
    END IF;

    IF (SELECT count(*) FROM public.organization_members m WHERE m.organization_id = NEW.organization_id) >= 200 THEN
        RAISE EXCEPTION 'An organization can have at most 200 members' USING ERRCODE = 'check_violation';
    END IF;

    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS prepare_organization_member ON public.organization_members;
CREATE TRIGGER prepare_organization_member
BEFORE INSERT ON public.organization_members
FOR EACH ROW EXECUTE FUNCTION coetl_access.prepare_organization_member();

NOTIFY pgrst, 'reload schema';

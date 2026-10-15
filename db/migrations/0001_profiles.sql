-- Profiles: one row per account, mirroring what the auth service holds, so the rest of the schema
-- can refer to a person without reaching into the auth schema.
--
-- The rows are written by a trigger on the auth service's user table, never by a client. The table
-- is in `public`, which the REST API exposes, and the stack grants new public tables to the anon
-- and authenticated roles by default - so row-level security is switched on and the grants are
-- withdrawn in the same migration that creates it, rather than leaving a window in which anyone
-- holding the public key can read every address.

-- New tables in `public` start closed. The stack's defaults grant every new one to the anon and
-- authenticated roles, which turns a table someone forgot to protect into one anyone can read with
-- the public key. A table that should be reachable is granted to a role by the migration that
-- creates it, so being reachable is always something a migration says.
ALTER DEFAULT PRIVILEGES FOR ROLE supabase_admin IN SCHEMA public
    REVOKE ALL ON TABLES FROM anon, authenticated;
ALTER DEFAULT PRIVILEGES FOR ROLE supabase_admin IN SCHEMA public
    REVOKE ALL ON SEQUENCES FROM anon, authenticated;
ALTER DEFAULT PRIVILEGES FOR ROLE supabase_admin IN SCHEMA public
    REVOKE ALL ON FUNCTIONS FROM anon, authenticated;

CREATE TABLE IF NOT EXISTS public.profiles (
    id uuid PRIMARY KEY REFERENCES auth.users (id) ON DELETE CASCADE,
    email text NOT NULL UNIQUE,
    full_name text NOT NULL,
    avatar_url text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE public.profiles ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE public.profiles FROM anon, authenticated;

-- Runs as its owner so that it can write the table whoever created the account, and with an empty
-- search path so that nothing it names can be redirected by a schema a caller controls.
CREATE OR REPLACE FUNCTION coetl.sync_profile()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
BEGIN
    -- An account with no address (an anonymous sign-in) has nothing to mirror.
    IF NEW.email IS NULL THEN
        RETURN NEW;
    END IF;

    INSERT INTO public.profiles (id, email, full_name, avatar_url)
    VALUES (
        NEW.id,
        NEW.email,
        COALESCE(NULLIF(NEW.raw_user_meta_data ->> 'full_name', ''), NEW.email),
        NEW.raw_user_meta_data ->> 'avatar_url'
    )
    ON CONFLICT (id) DO UPDATE
    SET email = EXCLUDED.email,
        full_name = EXCLUDED.full_name,
        avatar_url = EXCLUDED.avatar_url,
        updated_at = now();

    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION coetl.sync_profile() FROM PUBLIC;

DROP TRIGGER IF EXISTS on_auth_user_synced ON auth.users;
CREATE TRIGGER on_auth_user_synced
AFTER INSERT OR UPDATE OF email, raw_user_meta_data ON auth.users
FOR EACH ROW EXECUTE FUNCTION coetl.sync_profile();

-- Accounts that exist already get their profile too.
INSERT INTO public.profiles (id, email, full_name, avatar_url)
SELECT id,
       email,
       COALESCE(NULLIF(raw_user_meta_data ->> 'full_name', ''), email),
       raw_user_meta_data ->> 'avatar_url'
FROM auth.users
WHERE email IS NOT NULL
ON CONFLICT (id) DO NOTHING;

-- Uploaded input files: a private bucket, and who may reach what is in it.
--
-- Two kinds of caller, and neither is the service role, which bypasses every policy there is:
--
-- * A signed-in user, through the API, which forwards that user's own token. They may add, read,
--   replace and delete objects under `uploads/<their own id>/` and nowhere else, so the rule that
--   keeps one user out of another's files is enforced by the database whatever the API does.
--
-- * The workers that run workflows, which fetch a file by name on a user's behalf when a task
--   reads it. They hold a token for a role that can read this bucket and nothing else: it cannot
--   write or delete an object, and it has no access to any table in `public`.

-- 50 MiB, matching the largest upload the API accepts. Storage refuses anything bigger itself.
INSERT INTO storage.buckets (id, name, public, file_size_limit)
VALUES ('user-uploads', 'user-uploads', false, 52428800)
ON CONFLICT (id) DO UPDATE
SET public = false,
    file_size_limit = EXCLUDED.file_size_limit;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'coetl_worker') THEN
        CREATE ROLE coetl_worker NOLOGIN NOINHERIT;
    END IF;
END
$$;

-- Storage connects as its own role and switches to the caller's role for each request.
GRANT coetl_worker TO supabase_storage_admin;
GRANT USAGE ON SCHEMA storage TO coetl_worker;
GRANT SELECT ON storage.buckets, storage.objects TO coetl_worker;

DROP POLICY IF EXISTS "coetl users add their own uploads" ON storage.objects;
CREATE POLICY "coetl users add their own uploads" ON storage.objects
    FOR INSERT TO authenticated
    WITH CHECK (
        bucket_id = 'user-uploads'
        AND (storage.foldername(name))[1] = 'uploads'
        AND (storage.foldername(name))[2] = (SELECT auth.uid())::text
    );

DROP POLICY IF EXISTS "coetl users read their own uploads" ON storage.objects;
CREATE POLICY "coetl users read their own uploads" ON storage.objects
    FOR SELECT TO authenticated
    USING (
        bucket_id = 'user-uploads'
        AND (storage.foldername(name))[1] = 'uploads'
        AND (storage.foldername(name))[2] = (SELECT auth.uid())::text
    );

DROP POLICY IF EXISTS "coetl users replace their own uploads" ON storage.objects;
CREATE POLICY "coetl users replace their own uploads" ON storage.objects
    FOR UPDATE TO authenticated
    USING (
        bucket_id = 'user-uploads'
        AND (storage.foldername(name))[1] = 'uploads'
        AND (storage.foldername(name))[2] = (SELECT auth.uid())::text
    )
    WITH CHECK (
        bucket_id = 'user-uploads'
        AND (storage.foldername(name))[1] = 'uploads'
        AND (storage.foldername(name))[2] = (SELECT auth.uid())::text
    );

DROP POLICY IF EXISTS "coetl users delete their own uploads" ON storage.objects;
CREATE POLICY "coetl users delete their own uploads" ON storage.objects
    FOR DELETE TO authenticated
    USING (
        bucket_id = 'user-uploads'
        AND (storage.foldername(name))[1] = 'uploads'
        AND (storage.foldername(name))[2] = (SELECT auth.uid())::text
    );

DROP POLICY IF EXISTS "coetl workers read uploads" ON storage.objects;
CREATE POLICY "coetl workers read uploads" ON storage.objects
    FOR SELECT TO coetl_worker
    USING (bucket_id = 'user-uploads');

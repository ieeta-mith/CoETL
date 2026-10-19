-- The largest input file is 25 MiB, which is what the API accepts. The bucket is held to the same
-- figure, so a request that reaches Storage some other way is refused at the same size.

UPDATE storage.buckets
SET file_size_limit = 26214400
WHERE id = 'user-uploads';

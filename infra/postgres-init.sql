-- Extensions the schema depends on. Created once, on first container boot.
--   vector   -> document_chunks.embedding, profile name-variant embeddings
--   pg_trgm  -> fuzzy name matching in the recipient resolver (P5)
--   unaccent -> normalises transliterated names before trigram comparison
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS unaccent;

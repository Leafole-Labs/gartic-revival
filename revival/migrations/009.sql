-- 009: exportação de dados pessoais em segundo plano.
CREATE TABLE data_exports (
 id INTEGER PRIMARY KEY,
 user INTEGER NOT NULL REFERENCES users,
 status TEXT NOT NULL CHECK(status IN ('queued','processing','ready','failed','expired')),
 progress INTEGER NOT NULL DEFAULT 0 CHECK(progress BETWEEN 0 AND 100),
 stage TEXT CHECK(stage IS NULL OR stage IN ('queued','preparing','collecting','rendering',
   'packaging','verifying','ready','failed','expired')),
 requestedAt INTEGER NOT NULL,
 startedAt INTEGER,
 finishedAt INTEGER,
 expiresAt INTEGER,
 sizeBytes INTEGER CHECK(sizeBytes IS NULL OR sizeBytes>=0),
 errorCode TEXT CHECK(errorCode IS NULL OR length(errorCode)<=60)
) STRICT;
CREATE UNIQUE INDEX one_active_data_export ON data_exports(user)
 WHERE status IN ('queued','processing');
CREATE INDEX ix_data_exports_user_requested ON data_exports(user,requestedAt DESC,id DESC);

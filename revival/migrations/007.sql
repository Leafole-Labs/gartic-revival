-- 007: evidências de denúncia com metadados de origem, contexto limitado e imutabilidade.
CREATE TABLE report_evidence_v7 (
 id INTEGER PRIMARY KEY,
 caseId INTEGER NOT NULL REFERENCES cases,
 kind TEXT NOT NULL CHECK(kind IN ('directMessage','comment','post','roomMessage','user','room')),
 reference INTEGER,
 snapshot TEXT NOT NULL CHECK(json_valid(snapshot)),
 createdAt INTEGER NOT NULL,
 author INTEGER REFERENCES principals,
 originalCreatedAt INTEGER,
 context TEXT CHECK(context IS NULL OR json_valid(context))
) STRICT;
INSERT INTO report_evidence_v7(id,caseId,kind,reference,snapshot,createdAt)
 SELECT id,caseId,kind,reference,snapshot,createdAt FROM report_evidence;
DROP TABLE report_evidence;
ALTER TABLE report_evidence_v7 RENAME TO report_evidence;
CREATE INDEX ix_report_evidence_case ON report_evidence(caseId);
CREATE TRIGGER report_evidence_immutable_update
BEFORE UPDATE ON report_evidence
BEGIN
 SELECT RAISE(ABORT, 'report_evidence is immutable');
END;
CREATE TRIGGER report_evidence_immutable_delete
BEFORE DELETE ON report_evidence
BEGIN
 SELECT RAISE(ABORT, 'report_evidence is immutable');
END;

-- 008: lixeira de desenhos (restauração e exclusão definitiva).
ALTER TABLE drawings ADD COLUMN purgedAt INTEGER;
ALTER TABLE drawings ADD COLUMN trashPostState TEXT
 CHECK(trashPostState IS NULL OR trashPostState IN ('visible','withdrawn','hidden'));
UPDATE drawings
 SET trashPostState=(SELECT p.state FROM mural_posts p WHERE p.drawing=drawings.id)
 WHERE removedAt IS NOT NULL
   AND EXISTS(SELECT 1 FROM mural_posts p WHERE p.drawing=drawings.id);
CREATE INDEX ix_drawings_trash_author ON drawings(author,removedAt DESC,id DESC)
 WHERE removedAt IS NOT NULL AND purgedAt IS NULL;

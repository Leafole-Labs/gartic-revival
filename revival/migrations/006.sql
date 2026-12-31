-- 006: editor 2.0 (paleta), replays, conquistas, temporadas e permissão de restauração.
ALTER TABLE users ADD COLUMN canRestore INTEGER NOT NULL DEFAULT 0 CHECK(canRestore IN (0,1));
UPDATE users SET canRestore=1 WHERE role='moderator';

CREATE TABLE user_palettes (
 user INTEGER PRIMARY KEY REFERENCES users,
 colors TEXT NOT NULL CHECK(json_valid(colors)),
 updatedAt INTEGER NOT NULL
) STRICT;

CREATE TABLE replays (
 id INTEGER PRIMARY KEY,
 round INTEGER NOT NULL UNIQUE REFERENCES game_rounds,
 game INTEGER NOT NULL REFERENCES games,
 author INTEGER NOT NULL REFERENCES principals,
 shareKey TEXT UNIQUE CHECK(shareKey IS NULL OR length(shareKey)>=24),
 visibility TEXT NOT NULL DEFAULT 'private' CHECK(visibility IN ('private','shared')),
 state TEXT NOT NULL CHECK(state IN ('complete','interrupted')),
 durationMs INTEGER NOT NULL DEFAULT 0 CHECK(durationMs>=0),
 eventCount INTEGER NOT NULL DEFAULT 0 CHECK(eventCount>=0),
 createdAt INTEGER NOT NULL,
 updatedAt INTEGER NOT NULL
) STRICT;
CREATE INDEX ix_replays_author_createdAt ON replays(author,createdAt DESC,id DESC);
CREATE INDEX ix_replays_game ON replays(game);

CREATE TABLE replay_events (
 replay INTEGER NOT NULL REFERENCES replays,
 seq INTEGER NOT NULL CHECK(seq>=1),
 atMs INTEGER NOT NULL CHECK(atMs>=0),
 kind TEXT NOT NULL CHECK(length(trim(kind))>0) CHECK(length(kind)<=40),
 payload TEXT NOT NULL CHECK(json_valid(payload)) CHECK(length(payload)<=8192),
 PRIMARY KEY(replay,seq)
) STRICT;
CREATE INDEX ix_replay_events_replay_at ON replay_events(replay,atMs,seq);

CREATE TABLE achievements (
 id INTEGER PRIMARY KEY,
 code TEXT NOT NULL UNIQUE CHECK(length(trim(code))>0) CHECK(length(code)<=60),
 category TEXT NOT NULL CHECK(length(trim(category))>0) CHECK(length(category)<=40),
 title TEXT NOT NULL CHECK(length(trim(title))>0) CHECK(length(title)<=80),
 description TEXT NOT NULL CHECK(length(trim(description))>0) CHECK(length(description)<=240),
 metric TEXT NOT NULL CHECK(metric IN ('games_finished','drawings_created','correct_guesses',
   'published_drawings','comments_created','friends_accepted')),
 threshold INTEGER NOT NULL CHECK(threshold>=1),
 sortOrder INTEGER NOT NULL,
 active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1))
) STRICT;

CREATE TABLE user_achievements (
 user INTEGER NOT NULL REFERENCES users,
 achievement INTEGER NOT NULL REFERENCES achievements,
 unlockedAt INTEGER NOT NULL,
 PRIMARY KEY(user,achievement)
) STRICT;
CREATE INDEX ix_user_achievements_user_unlocked ON user_achievements(user,unlockedAt DESC);

INSERT INTO achievements(code,category,title,description,metric,threshold,sortOrder,active) VALUES
 ('first_game','Participação','Primeira partida','Conclua sua primeira partida.','games_finished',1,10,1),
 ('games_10','Participação','10 partidas concluídas','Conclua 10 partidas.','games_finished',10,20,1),
 ('games_50','Participação','50 partidas concluídas','Conclua 50 partidas.','games_finished',50,30,1),
 ('games_100','Participação','100 partidas concluídas','Conclua 100 partidas.','games_finished',100,40,1),
 ('first_drawing','Desenho','Primeiro desenho','Salve ou conclua seu primeiro desenho.','drawings_created',1,50,1),
 ('drawings_10','Desenho','10 desenhos realizados','Realize 10 desenhos.','drawings_created',10,60,1),
 ('drawings_50','Desenho','50 desenhos realizados','Realize 50 desenhos.','drawings_created',50,70,1),
 ('drawings_100','Desenho','100 desenhos realizados','Realize 100 desenhos.','drawings_created',100,80,1),
 ('first_hit','Acertos','Primeiro acerto','Acerte uma palavra em uma partida.','correct_guesses',1,90,1),
 ('hits_10','Acertos','10 acertos','Acerte 10 palavras em partidas.','correct_guesses',10,100,1),
 ('hits_50','Acertos','50 acertos','Acerte 50 palavras em partidas.','correct_guesses',50,110,1),
 ('first_published','Comunidade','Primeiro desenho publicado','Publique um desenho no mural.','published_drawings',1,120,1),
 ('first_comment','Comunidade','Primeiro comentário','Publique um comentário em um desenho.','comments_created',1,130,1),
 ('first_friend','Comunidade','Primeira amizade aceita','Aceite uma solicitação de amizade.','friends_accepted',1,140,1);

CREATE TABLE seasons (
 id INTEGER PRIMARY KEY,
 kind TEXT NOT NULL CHECK(kind IN ('weekly','monthly')),
 key TEXT NOT NULL UNIQUE CHECK(length(trim(key))>0),
 startsAt INTEGER NOT NULL,
 endsAt INTEGER NOT NULL CHECK(endsAt>startsAt),
 state TEXT NOT NULL CHECK(state IN ('active','closed')),
 closedAt INTEGER,
 createdAt INTEGER NOT NULL,
 CHECK((state='closed')=(closedAt IS NOT NULL))
) STRICT;
CREATE UNIQUE INDEX one_active_season ON seasons(kind) WHERE state='active';
CREATE INDEX ix_seasons_kind_startsAt ON seasons(kind,startsAt DESC,id DESC);

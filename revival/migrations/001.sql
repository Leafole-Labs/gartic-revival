CREATE TABLE schema_migrations (
 version INTEGER PRIMARY KEY CHECK(version>0), checksum BLOB NOT NULL CHECK(length(checksum)=32), appliedAt INTEGER NOT NULL
) STRICT;

CREATE TABLE principals (
 id INTEGER PRIMARY KEY, kind TEXT NOT NULL CHECK(length(trim(kind))>0) CHECK(kind IN ('anon','guest','user')),
 nick TEXT, nickKey TEXT UNIQUE, createdAt INTEGER NOT NULL, retiredAt INTEGER,
 CHECK((nick IS NULL)=(nickKey IS NULL)),
 CHECK((kind='anon' AND nick IS NULL) OR (kind!='anon' AND
 ((nick IS NOT NULL AND length(nick) BETWEEN 3 AND 18 AND nick NOT GLOB '*[^a-zA-Z0-9_]*' AND nickKey=lower(nick))
 OR (kind='guest' AND retiredAt IS NOT NULL AND nick IS NULL))))
) STRICT;

CREATE TABLE users (
 id INTEGER PRIMARY KEY REFERENCES principals, name TEXT NOT NULL CHECK(length(trim(name))>0) CHECK(length(trim(name)) BETWEEN 1 AND 40),
 email TEXT NOT NULL CHECK(length(trim(email))>0) CHECK(length(trim(email)) BETWEEN 1 AND 50), emailKey TEXT NOT NULL CHECK(length(trim(emailKey))>0) UNIQUE,
 passwordHash TEXT NOT NULL CHECK(length(trim(passwordHash))>0) CHECK(passwordHash LIKE '$argon2id$%'),
 role TEXT NOT NULL CHECK(length(trim(role))>0) CHECK(role IN ('user','moderator')),
 status TEXT NOT NULL CHECK(length(trim(status))>0) CHECK(status IN ('pending','active','suspended','disabled')),
 acceptedAt INTEGER NOT NULL, policyVersion TEXT NOT NULL CHECK(length(trim(policyVersion))>0), verifiedAt INTEGER, until INTEGER,
 avatar BLOB CHECK(length(avatar)<=524288), revision INTEGER NOT NULL CHECK(revision>=1),
 CHECK(status!='suspended' OR until IS NOT NULL), CHECK(status!='active' OR verifiedAt IS NOT NULL)
) STRICT;

CREATE TABLE user_sessions (
 id INTEGER PRIMARY KEY, principal INTEGER NOT NULL REFERENCES principals,
 digest BLOB NOT NULL UNIQUE CHECK(length(digest)=32), csrfDigest BLOB NOT NULL CHECK(length(csrfDigest)=32),
 createdAt INTEGER NOT NULL, lastSeenAt INTEGER NOT NULL, expiresAt INTEGER NOT NULL, revokedAt INTEGER,
 CHECK(expiresAt>createdAt)
) STRICT;

CREATE TABLE account_tokens (
 id INTEGER PRIMARY KEY, user INTEGER NOT NULL REFERENCES users, purpose TEXT NOT NULL CHECK(length(trim(purpose))>0) CHECK(purpose IN ('verify','reset')),
 digest BLOB NOT NULL UNIQUE CHECK(length(digest)=32), createdAt INTEGER NOT NULL,
 expiresAt INTEGER NOT NULL CHECK(expiresAt>createdAt), consumedAt INTEGER
) STRICT;

CREATE TABLE request_receipts (
 principal INTEGER NOT NULL REFERENCES principals, operation TEXT NOT NULL CHECK(length(trim(operation))>0), requestKey TEXT NOT NULL CHECK(length(trim(requestKey))>0),
 fingerprint BLOB NOT NULL CHECK(length(fingerprint)=32), result TEXT NOT NULL CHECK(length(trim(result))>0) CHECK(json_valid(result)),
 expiresAt INTEGER NOT NULL, PRIMARY KEY(principal,operation,requestKey)
) STRICT;

CREATE TABLE friendships (
 id INTEGER PRIMARY KEY, lowUser INTEGER NOT NULL REFERENCES users, highUser INTEGER NOT NULL REFERENCES users,
 requester INTEGER NOT NULL REFERENCES users, state TEXT NOT NULL CHECK(length(trim(state))>0) CHECK(state IN ('pending','accepted')),
 createdAt INTEGER NOT NULL, updatedAt INTEGER NOT NULL, UNIQUE(lowUser,highUser),
 CHECK(lowUser<highUser AND requester IN (lowUser,highUser))
) STRICT;

CREATE TABLE notes (
 id INTEGER PRIMARY KEY, owner INTEGER NOT NULL REFERENCES users, author INTEGER NOT NULL REFERENCES users,
 parent INTEGER REFERENCES notes, body TEXT NOT NULL CHECK(length(trim(body))>0) CHECK(length(trim(body)) BETWEEN 1 AND 500),
 createdAt INTEGER NOT NULL, removedAt INTEGER
) STRICT;

CREATE TABLE news (
 id INTEGER PRIMARY KEY, author INTEGER NOT NULL REFERENCES users,
 title TEXT NOT NULL CHECK(length(trim(title))>0) CHECK(length(trim(title)) BETWEEN 1 AND 100),
 body TEXT NOT NULL CHECK(length(trim(body))>0) CHECK(length(trim(body)) BETWEEN 1 AND 10000),
 publishedAt INTEGER, removedAt INTEGER, revision INTEGER NOT NULL CHECK(revision>=1)
) STRICT;

CREATE TABLE categories (
 id INTEGER PRIMARY KEY, name TEXT NOT NULL CHECK(length(trim(name))>0) CHECK(length(trim(name)) BETWEEN 1 AND 60),
 nameKey TEXT NOT NULL CHECK(length(trim(nameKey))>0) UNIQUE, active INTEGER NOT NULL CHECK(active IN (0,1))
) STRICT;

CREATE TABLE words (
 id INTEGER PRIMARY KEY, category INTEGER NOT NULL REFERENCES categories,
 term TEXT NOT NULL CHECK(length(trim(term))>0) CHECK(length(trim(term)) BETWEEN 1 AND 60),
 answerKey TEXT NOT NULL CHECK(length(trim(answerKey))>0) CHECK(length(trim(answerKey)) BETWEEN 1 AND 60),
 difficulty INTEGER NOT NULL CHECK(difficulty BETWEEN 1 AND 3),
 active INTEGER NOT NULL CHECK(active IN (0,1)), UNIQUE(category,answerKey)
) STRICT;

CREATE TABLE rooms (
 id INTEGER PRIMARY KEY, publicKey TEXT NOT NULL CHECK(length(trim(publicKey))>0) UNIQUE, owner INTEGER REFERENCES users,
 name TEXT NOT NULL CHECK(length(trim(name))>0) CHECK(length(trim(name)) BETWEEN 3 AND 40), nameKey TEXT NOT NULL CHECK(length(trim(nameKey))>0),
 kind TEXT NOT NULL CHECK(length(trim(kind))>0) CHECK(kind IN ('standard','created')), visibility TEXT NOT NULL CHECK(length(trim(visibility))>0) CHECK(visibility IN ('public','private')),
 passwordHash TEXT CHECK(passwordHash LIKE '$argon2id$%'), capacity INTEGER NOT NULL CHECK(capacity BETWEEN 2 AND 12),
 target INTEGER NOT NULL CHECK(target BETWEEN 50 AND 500), drawSec INTEGER NOT NULL CHECK(drawSec BETWEEN 30 AND 180),
 intervalSec INTEGER NOT NULL CHECK(intervalSec BETWEEN 5 AND 30), difficulty INTEGER NOT NULL CHECK(difficulty BETWEEN 0 AND 3),
 toolkit TEXT NOT NULL CHECK(length(trim(toolkit))>0) CHECK(toolkit IN ('basic','full')), revision INTEGER NOT NULL CHECK(revision>=1),
 createdAt INTEGER NOT NULL, archivedAt INTEGER,
 CHECK(visibility!='private' OR passwordHash IS NOT NULL),
 CHECK((kind='standard' AND owner IS NULL AND visibility='public' AND passwordHash IS NULL)
 OR (kind='created' AND owner IS NOT NULL))
) STRICT;

CREATE TABLE room_categories (
 room INTEGER NOT NULL REFERENCES rooms, category INTEGER NOT NULL REFERENCES categories, PRIMARY KEY(room,category)
) STRICT;

CREATE TABLE room_members (
 id INTEGER PRIMARY KEY, room INTEGER NOT NULL REFERENCES rooms, principal INTEGER NOT NULL REFERENCES principals,
 joinedAt INTEGER NOT NULL, leftAt INTEGER, reason TEXT CHECK(reason IN ('leave','timeout','kick','restart','closed')),
 UNIQUE(id,room,principal), CHECK((leftAt IS NULL)=(reason IS NULL)), CHECK(leftAt>=joinedAt)
) STRICT;

CREATE TABLE room_blocks (
 room INTEGER NOT NULL REFERENCES rooms, principal INTEGER NOT NULL REFERENCES principals,
 actor INTEGER NOT NULL REFERENCES users, reason TEXT NOT NULL CHECK(length(trim(reason))>0) CHECK(length(trim(reason)) BETWEEN 1 AND 500),
 createdAt INTEGER NOT NULL, until INTEGER NOT NULL CHECK(until>createdAt), PRIMARY KEY(room,principal)
) STRICT;

CREATE TABLE games (
 id INTEGER PRIMARY KEY, room INTEGER NOT NULL REFERENCES rooms, config TEXT NOT NULL CHECK(length(trim(config))>0) CHECK(json_valid(config)),
 rankedCategory INTEGER REFERENCES categories, state TEXT NOT NULL CHECK(length(trim(state))>0) CHECK(state IN ('running','finished','interrupted','void')),
 startedAt INTEGER NOT NULL, endedAt INTEGER, winner INTEGER REFERENCES principals, UNIQUE(id,room),
 CHECK((state='running')=(endedAt IS NULL)), CHECK(winner IS NULL OR state IN ('finished','void')),
 FOREIGN KEY(id,winner) REFERENCES game_players(game,principal) DEFERRABLE INITIALLY DEFERRED
) STRICT;

CREATE TABLE game_players (
 game INTEGER NOT NULL REFERENCES games, principal INTEGER NOT NULL REFERENCES principals,
 room INTEGER NOT NULL REFERENCES rooms, member INTEGER NOT NULL REFERENCES room_members,
 position INTEGER NOT NULL CHECK(position BETWEEN 1 AND 12), nickSnapshot TEXT NOT NULL CHECK(length(trim(nickSnapshot))>0), abandonedAt INTEGER,
 PRIMARY KEY(game,principal), UNIQUE(game,position),
 FOREIGN KEY(game,room) REFERENCES games(id,room),
 FOREIGN KEY(member,room,principal) REFERENCES room_members(id,room,principal)
) STRICT;

CREATE TABLE game_rounds (
 id INTEGER PRIMARY KEY, game INTEGER NOT NULL REFERENCES games, ordinal INTEGER NOT NULL CHECK(ordinal BETWEEN 1 AND 60),
 cycle INTEGER NOT NULL CHECK(cycle BETWEEN 1 AND 5), artist INTEGER NOT NULL REFERENCES principals,
 word INTEGER NOT NULL REFERENCES words, termSnapshot TEXT NOT NULL CHECK(length(trim(termSnapshot))>0), answerKey TEXT NOT NULL CHECK(length(trim(answerKey))>0),
 startedAt INTEGER NOT NULL, deadline INTEGER NOT NULL CHECK(deadline>startedAt), endedAt INTEGER,
 state TEXT NOT NULL CHECK(length(trim(state))>0) CHECK(state IN ('open','closed','cancelled')), reason TEXT CHECK(reason IN ('all','time','departure','abort')),
 UNIQUE(game,ordinal), UNIQUE(id,game), FOREIGN KEY(game,artist) REFERENCES game_players,
 CHECK((state='open')=(endedAt IS NULL)), CHECK((state='open')=(reason IS NULL))
) STRICT;

CREATE TABLE guesses (
 id INTEGER PRIMARY KEY, round INTEGER NOT NULL REFERENCES game_rounds, game INTEGER NOT NULL REFERENCES games,
 principal INTEGER NOT NULL REFERENCES principals, commandKey TEXT NOT NULL CHECK(length(trim(commandKey))>0),
 body TEXT NOT NULL CHECK(length(trim(body))>0) CHECK(length(trim(body)) BETWEEN 1 AND 60), receivedAt INTEGER NOT NULL,
 elapsedMs INTEGER NOT NULL CHECK(elapsedMs>=0), correct INTEGER NOT NULL CHECK(correct IN (0,1)),
 UNIQUE(round,principal,commandKey), UNIQUE(id,round),
 FOREIGN KEY(round,game) REFERENCES game_rounds(id,game), FOREIGN KEY(game,principal) REFERENCES game_players
) STRICT;

CREATE TABLE scores (
 round INTEGER NOT NULL REFERENCES game_rounds, game INTEGER NOT NULL REFERENCES games,
 principal INTEGER NOT NULL REFERENCES principals, guess INTEGER NOT NULL REFERENCES guesses,
 kind TEXT NOT NULL CHECK(length(trim(kind))>0) CHECK(kind IN ('guess','artist')), points INTEGER NOT NULL,
 PRIMARY KEY(guess,kind), FOREIGN KEY(guess,round) REFERENCES guesses(id,round),
 FOREIGN KEY(round,game) REFERENCES game_rounds(id,game), FOREIGN KEY(game,principal) REFERENCES game_players,
 CHECK((kind='guess' AND points BETWEEN 10 AND 20) OR (kind='artist' AND points=5))
) STRICT;

CREATE TABLE messages (
 id INTEGER PRIMARY KEY, room INTEGER NOT NULL REFERENCES rooms, game INTEGER REFERENCES games,
 member INTEGER NOT NULL REFERENCES room_members, principal INTEGER NOT NULL REFERENCES principals,
 commandKey TEXT NOT NULL CHECK(length(trim(commandKey))>0), body TEXT NOT NULL CHECK(length(trim(body))>0) CHECK(length(trim(body)) BETWEEN 1 AND 240),
 createdAt INTEGER NOT NULL, removedAt INTEGER, UNIQUE(member,commandKey),
 FOREIGN KEY(member,room,principal) REFERENCES room_members(id,room,principal),
 FOREIGN KEY(game,room) REFERENCES games(id,room)
) STRICT;

CREATE TABLE drawings (
 id INTEGER PRIMARY KEY, author INTEGER NOT NULL REFERENCES principals, round INTEGER UNIQUE REFERENCES game_rounds,
 operations BLOB NOT NULL CHECK(length(operations)<=524288 AND json_valid(CAST(operations AS TEXT))),
 preview BLOB CHECK(length(preview)<=524288), revision INTEGER NOT NULL CHECK(revision>=1),
 createdAt INTEGER NOT NULL, updatedAt INTEGER NOT NULL, removedAt INTEGER
) STRICT;

CREATE TABLE mural_posts (
 id INTEGER PRIMARY KEY, drawing INTEGER NOT NULL UNIQUE REFERENCES drawings,
 title TEXT NOT NULL CHECK(length(trim(title))>0) CHECK(length(trim(title)) BETWEEN 1 AND 100), titleKey TEXT NOT NULL CHECK(length(trim(titleKey))>0),
 state TEXT NOT NULL CHECK(length(trim(state))>0) CHECK(state IN ('visible','withdrawn','hidden')), publishedAt INTEGER NOT NULL, updatedAt INTEGER NOT NULL
) STRICT;

CREATE TABLE comments (
 id INTEGER PRIMARY KEY, post INTEGER NOT NULL REFERENCES mural_posts, author INTEGER NOT NULL REFERENCES users,
 body TEXT NOT NULL CHECK(length(trim(body))>0) CHECK(length(trim(body)) BETWEEN 1 AND 500), createdAt INTEGER NOT NULL, removedAt INTEGER
) STRICT;

CREATE TABLE cases (
 id INTEGER PRIMARY KEY, publicKey TEXT NOT NULL CHECK(length(trim(publicKey))>0) UNIQUE, kind TEXT NOT NULL CHECK(length(trim(kind))>0) CHECK(kind IN ('report','suggest','dispute','contact')),
 author INTEGER REFERENCES users, body TEXT NOT NULL CHECK(length(trim(body))>0) CHECK(length(trim(body)) BETWEEN 1 AND 2000),
 state TEXT NOT NULL CHECK(length(trim(state))>0) CHECK(state IN ('open','assigned','resolved','rejected')), assignee INTEGER REFERENCES users,
 createdAt INTEGER NOT NULL, closedAt INTEGER, contactName TEXT CHECK(length(trim(contactName)) BETWEEN 1 AND 80),
 contactEmail TEXT CHECK(length(trim(contactEmail)) BETWEEN 1 AND 254), category INTEGER REFERENCES categories,
 proposedTerm TEXT CHECK(length(trim(proposedTerm)) BETWEEN 1 AND 60), word INTEGER REFERENCES words,
 targetUser INTEGER REFERENCES users, room INTEGER REFERENCES rooms, post INTEGER REFERENCES mural_posts,
 comment INTEGER REFERENCES comments, note INTEGER REFERENCES notes, message INTEGER REFERENCES messages, game INTEGER REFERENCES games,
 CHECK((state='open')=(assignee IS NULL)), CHECK((state IN ('resolved','rejected'))=(closedAt IS NOT NULL)),
 CHECK(kind='contact' OR author IS NOT NULL),
 CHECK((kind='contact')=(contactName IS NOT NULL) AND (kind='contact')=(contactEmail IS NOT NULL)),
 CHECK((kind='suggest')=(category IS NOT NULL) AND (kind='suggest')=(proposedTerm IS NOT NULL)),
 CHECK((kind='dispute')=(word IS NOT NULL)),
 CHECK((targetUser IS NOT NULL)+(room IS NOT NULL)+(post IS NOT NULL)+(comment IS NOT NULL)+
 (note IS NOT NULL)+(message IS NOT NULL)+(game IS NOT NULL)=(kind='report'))
) STRICT;

CREATE TABLE case_actions (
 id INTEGER PRIMARY KEY, caseId INTEGER NOT NULL REFERENCES cases, actor INTEGER NOT NULL REFERENCES users,
 action TEXT NOT NULL CHECK(length(trim(action))>0) CHECK(action IN ('claim','reject','reply','hide','suspend','disable','archive','void','addWord','disableWord','resolve')),
 reason TEXT NOT NULL CHECK(length(trim(reason))>0) CHECK(length(trim(reason)) BETWEEN 1 AND 2000), createdAt INTEGER NOT NULL, until INTEGER,
 delivery TEXT CHECK(delivery IN ('pending','local','failed'))
) STRICT;

CREATE UNIQUE INDEX one_seat ON room_members(principal) WHERE leftAt IS NULL;
CREATE UNIQUE INDEX one_game ON games(room) WHERE state='running';
CREATE UNIQUE INDEX one_round ON game_rounds(game) WHERE state='open';
CREATE UNIQUE INDEX one_hit ON guesses(round,principal) WHERE correct=1;
CREATE UNIQUE INDEX one_token ON account_tokens(user,purpose) WHERE consumedAt IS NULL;
CREATE INDEX listed_rooms ON rooms(kind,visibility,nameKey,id) WHERE archivedAt IS NULL;
CREATE INDEX ix_user_sessions_principal_revokedAt_expiresAt ON user_sessions(principal,revokedAt,expiresAt);
CREATE INDEX ix_user_sessions_expiresAt ON user_sessions(expiresAt);
CREATE INDEX ix_account_tokens_expiresAt ON account_tokens(expiresAt);
CREATE INDEX ix_account_tokens_user ON account_tokens(user);
CREATE INDEX ix_request_receipts_expiresAt ON request_receipts(expiresAt);
CREATE INDEX ix_friendships_highUser_state ON friendships(highUser,state);
CREATE INDEX ix_friendships_requester ON friendships(requester);
CREATE INDEX ix_notes_owner_createdAt_id ON notes(owner,createdAt,id);
CREATE INDEX ix_notes_author ON notes(author);
CREATE INDEX ix_notes_parent ON notes(parent);
CREATE INDEX ix_news_publishedAt_id ON news(publishedAt,id);
CREATE INDEX ix_news_author ON news(author);
CREATE INDEX ix_rooms_owner ON rooms(owner);
CREATE INDEX ix_room_categories_category_room ON room_categories(category,room);
CREATE INDEX ix_room_members_room_leftAt ON room_members(room,leftAt);
CREATE INDEX ix_room_members_principal ON room_members(principal);
CREATE INDEX ix_room_blocks_until ON room_blocks(until);
CREATE INDEX ix_room_blocks_actor ON room_blocks(actor);
CREATE INDEX ix_room_blocks_principal ON room_blocks(principal);
CREATE INDEX ix_words_category_active_difficulty_id ON words(category,active,difficulty,id);
CREATE INDEX ix_games_state_endedAt_id ON games(state,endedAt,id);
CREATE INDEX ix_games_rankedCategory_state_endedAt ON games(rankedCategory,state,endedAt);
CREATE INDEX ix_games_room ON games(room);
CREATE INDEX ix_games_winner ON games(winner);
CREATE INDEX ix_game_players_principal_game ON game_players(principal,game);
CREATE INDEX ix_game_players_member_room_principal ON game_players(member,room,principal);
CREATE INDEX ix_game_players_game_room ON game_players(game,room);
CREATE INDEX ix_game_players_room ON game_players(room);
CREATE INDEX ix_game_rounds_game_artist ON game_rounds(game,artist);
CREATE INDEX ix_game_rounds_artist ON game_rounds(artist);
CREATE INDEX ix_game_rounds_word ON game_rounds(word);
CREATE INDEX ix_guesses_round_receivedAt ON guesses(round,receivedAt);
CREATE INDEX ix_guesses_round_game ON guesses(round,game);
CREATE INDEX ix_guesses_game_principal ON guesses(game,principal);
CREATE INDEX ix_guesses_principal ON guesses(principal);
CREATE INDEX ix_scores_game_principal ON scores(game,principal);
CREATE INDEX ix_scores_guess_round ON scores(guess,round);
CREATE INDEX ix_scores_round_game ON scores(round,game);
CREATE INDEX ix_scores_principal ON scores(principal);
CREATE INDEX ix_messages_room_createdAt_id ON messages(room,createdAt,id);
CREATE INDEX ix_messages_member_room_principal ON messages(member,room,principal);
CREATE INDEX ix_messages_game_room ON messages(game,room);
CREATE INDEX ix_messages_principal ON messages(principal);
CREATE INDEX ix_drawings_author_updatedAt_id ON drawings(author,updatedAt,id);
CREATE INDEX ix_mural_posts_state_publishedAt_id ON mural_posts(state,publishedAt,id);
CREATE INDEX ix_comments_post_createdAt_id ON comments(post,createdAt,id);
CREATE INDEX ix_comments_author ON comments(author);
CREATE INDEX ix_cases_state_createdAt_id ON cases(state,createdAt,id);
CREATE INDEX ix_cases_author_createdAt ON cases(author,createdAt);
CREATE INDEX ix_cases_assignee ON cases(assignee);
CREATE INDEX ix_cases_category ON cases(category);
CREATE INDEX ix_cases_word ON cases(word);
CREATE INDEX ix_cases_targetUser ON cases(targetUser);
CREATE INDEX ix_cases_room ON cases(room);
CREATE INDEX ix_cases_post ON cases(post);
CREATE INDEX ix_cases_comment ON cases(comment);
CREATE INDEX ix_cases_note ON cases(note);
CREATE INDEX ix_cases_message ON cases(message);
CREATE INDEX ix_cases_game ON cases(game);
CREATE INDEX ix_case_actions_caseId_createdAt ON case_actions(caseId,createdAt);
CREATE INDEX ix_case_actions_actor ON case_actions(actor);

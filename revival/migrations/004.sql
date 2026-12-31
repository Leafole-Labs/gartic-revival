-- 004: amigos/presenca, curtidas, comentarios, mensagens privadas, privacidade e administracao.
-- Mantem todos os dados existentes; a unica tabela reconstruida e friendships (novo estado 'declined').
CREATE TABLE friendships_new (
 id INTEGER PRIMARY KEY, lowUser INTEGER NOT NULL REFERENCES users, highUser INTEGER NOT NULL REFERENCES users,
 requester INTEGER NOT NULL REFERENCES users,
 state TEXT NOT NULL CHECK(length(trim(state))>0) CHECK(state IN ('pending','accepted','declined')),
 createdAt INTEGER NOT NULL, updatedAt INTEGER NOT NULL, UNIQUE(lowUser,highUser),
 CHECK(lowUser<highUser AND requester IN (lowUser,highUser))
) STRICT;

INSERT INTO friendships_new(id,lowUser,highUser,requester,state,createdAt,updatedAt)
SELECT id,lowUser,highUser,requester,state,createdAt,updatedAt FROM friendships;

DROP TABLE friendships;
ALTER TABLE friendships_new RENAME TO friendships;
CREATE INDEX ix_friendships_highUser_state ON friendships(highUser,state);
CREATE INDEX ix_friendships_requester ON friendships(requester);

CREATE TABLE blocks (
 blocker INTEGER NOT NULL REFERENCES users, blocked INTEGER NOT NULL REFERENCES users,
 createdAt INTEGER NOT NULL, PRIMARY KEY(blocker,blocked), CHECK(blocker!=blocked)
) STRICT;
CREATE INDEX ix_blocks_blocked ON blocks(blocked,blocker);

CREATE TABLE post_likes (
 post INTEGER NOT NULL REFERENCES mural_posts, user INTEGER NOT NULL REFERENCES users,
 createdAt INTEGER NOT NULL, PRIMARY KEY(post,user)
) STRICT;
CREATE INDEX ix_post_likes_user_post ON post_likes(user,post);
CREATE INDEX ix_post_likes_post_createdAt ON post_likes(post,createdAt);

CREATE TABLE direct_messages (
 id INTEGER PRIMARY KEY, sender INTEGER NOT NULL REFERENCES users, recipient INTEGER NOT NULL REFERENCES users,
 body TEXT NOT NULL CHECK(length(trim(body))>0) CHECK(length(body) BETWEEN 1 AND 1000),
 createdAt INTEGER NOT NULL, readAt INTEGER, CHECK(sender!=recipient)
) STRICT;
CREATE INDEX ix_direct_messages_pair ON direct_messages(sender,recipient,id);
CREATE INDEX ix_direct_messages_reverse ON direct_messages(recipient,sender,id);
CREATE INDEX ix_direct_messages_unread ON direct_messages(recipient,readAt,id);

CREATE TABLE user_privacy (
 user INTEGER PRIMARY KEY REFERENCES users,
 showOnline INTEGER NOT NULL DEFAULT 1 CHECK(showOnline IN (0,1)),
 showRoom INTEGER NOT NULL DEFAULT 1 CHECK(showRoom IN (0,1)),
 friendRequests TEXT NOT NULL DEFAULT 'everyone'
   CHECK(friendRequests IN ('everyone','friendsOfFriends','nobody')),
 directMessages TEXT NOT NULL DEFAULT 'everyone'
   CHECK(directMessages IN ('everyone','friends','nobody')),
 showActivity INTEGER NOT NULL DEFAULT 1 CHECK(showActivity IN (0,1)),
 showPosts INTEGER NOT NULL DEFAULT 1 CHECK(showPosts IN (0,1)),
 updatedAt INTEGER NOT NULL
) STRICT;

INSERT INTO user_privacy(user,showOnline,showRoom,friendRequests,directMessages,showActivity,showPosts,updatedAt)
SELECT id,1,1,'everyone','everyone',1,1,CAST(strftime('%s','now') AS INTEGER)*1000 FROM users;

CREATE TABLE admin_audit (
 id INTEGER PRIMARY KEY, admin INTEGER NOT NULL REFERENCES users,
 action TEXT NOT NULL CHECK(length(trim(action))>0) CHECK(length(action)<=60),
 targetType TEXT NOT NULL CHECK(length(trim(targetType))>0) CHECK(length(targetType)<=30),
 targetId INTEGER,
 reason TEXT NOT NULL CHECK(length(trim(reason))>0) CHECK(length(reason)<=2000),
 metadata TEXT NOT NULL DEFAULT '{}' CHECK(json_valid(metadata)),
 createdAt INTEGER NOT NULL
) STRICT;
CREATE INDEX ix_admin_audit_createdAt_id ON admin_audit(createdAt,id);
CREATE INDEX ix_admin_audit_admin ON admin_audit(admin);
CREATE INDEX ix_admin_audit_target ON admin_audit(targetType,targetId);

CREATE TABLE report_evidence (
 id INTEGER PRIMARY KEY, caseId INTEGER NOT NULL REFERENCES cases,
 kind TEXT NOT NULL CHECK(kind IN ('directMessage','comment','post','roomMessage','user')),
 reference INTEGER, snapshot TEXT NOT NULL CHECK(json_valid(snapshot)),
 createdAt INTEGER NOT NULL
) STRICT;
CREATE INDEX ix_report_evidence_case ON report_evidence(caseId);

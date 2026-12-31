-- 005: conta reservada SISTEMA para mensagens automáticas de decisões de denúncias.
-- Senha inutilizável (não corresponde a hash Argon2id válido), sem login/reset.
INSERT INTO principals(kind,nick,nickKey,createdAt)
SELECT 'user','SISTEMA','sistema',CAST(strftime('%s','now') AS INTEGER)*1000
WHERE NOT EXISTS(SELECT 1 FROM principals WHERE nickKey='sistema');

INSERT INTO users(id,name,email,emailKey,passwordHash,role,status,acceptedAt,policyVersion,revision,verifiedAt)
SELECT p.id,'Sistema','sistema@revival.invalid','sistema@revival.invalid','$argon2id$reserved',
       'user','active',p.createdAt,'1',1,p.createdAt
FROM principals p
WHERE p.nickKey='sistema' AND NOT EXISTS(SELECT 1 FROM users u WHERE u.id=p.id);

INSERT INTO user_privacy(user,showOnline,showRoom,friendRequests,directMessages,showActivity,showPosts,updatedAt)
SELECT p.id,0,0,'nobody','nobody',1,1,p.createdAt
FROM principals p
WHERE p.nickKey='sistema' AND NOT EXISTS(SELECT 1 FROM user_privacy up WHERE up.user=p.id);

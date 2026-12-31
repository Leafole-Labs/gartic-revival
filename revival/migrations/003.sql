-- Tema Minecraft: desativa somente "mesa" e acrescenta os termos pedidos que ainda não existirem.
-- Não altera os demais temas nem reativa/remove outros termos.
UPDATE words SET active=0
WHERE category=(SELECT id FROM categories WHERE nameKey='minecraft')
  AND answerKey='mesa';

WITH additions(term, answerKey) AS (VALUES
  ('casa','casa'),
  ('castelo','castelo'),
  ('torre','torre'),
  ('ponte','ponte'),
  ('mina','mina'),
  ('vila','vila'),
  ('barco','barco'),
  ('foguete','foguete'),
  ('estátua','estatua'),
  ('labirinto','labirinto'),
  ('creeper','creeper'),
  ('zumbi','zumbi'),
  ('esqueleto','esqueleto'),
  ('enderman','enderman'),
  ('dragão','dragao'),
  ('vaca','vaca'),
  ('lobo','lobo'),
  ('aranha','aranha'),
  ('aldeão','aldeao'),
  ('arco','arco'),
  ('TNT','tnt'),
  ('balde','balde'),
  ('vulcão','vulcao'),
  ('ilha','ilha'),
  ('deserto','deserto'),
  ('neve','neve'),
  ('arco-íris','arco iris'),
  ('eclipse','eclipse'),
  ('praia','praia')
)
INSERT INTO words(category, term, answerKey, difficulty, active)
SELECT c.id, a.term, a.answerKey, 2, 1
FROM categories c CROSS JOIN additions a
WHERE c.nameKey='minecraft'
ON CONFLICT(category, answerKey) DO NOTHING;

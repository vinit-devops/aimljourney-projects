-- Four changes in the north company. South changes nothing.
UPDATE documents SET text = 'Travel costs are paid back within 7 days.' WHERE doc = 'n1'; -- new text
UPDATE documents SET groups = '{finance}' WHERE doc = 'n3';                               -- staff may no longer read it
UPDATE documents SET deleted = true, text = '', groups = '{}' WHERE doc = 'n6';           -- deleted
INSERT INTO documents (doc, number, tenant, groups, text, vector) VALUES                  -- new
  ('n8', 12, 'north', '{staff}', 'Night trains count as working time.', '[1, 0.3, 0, 0.1]');

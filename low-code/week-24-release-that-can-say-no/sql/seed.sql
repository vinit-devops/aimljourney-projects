-- The data the platform must not lose.
CREATE TABLE documents (id serial PRIMARY KEY, tenant text NOT NULL, body text NOT NULL, added_on date NOT NULL);
CREATE TABLE audit_log (id serial PRIMARY KEY, document_id int REFERENCES documents, action text NOT NULL);
INSERT INTO documents (tenant, body, added_on)
SELECT CASE WHEN n % 3 = 0 THEN 'globex' ELSE 'acme' END, 'document ' || n || ' ' || md5(n::text), date '2026-01-01' + n % 150 FROM generate_series(1, 5000) n;
INSERT INTO audit_log (document_id, action) SELECT 1 + n % 5000, CASE WHEN n % 4 = 0 THEN 'read' ELSE 'indexed' END FROM generate_series(1, 12000) n;

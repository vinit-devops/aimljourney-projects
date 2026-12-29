-- An append-only log. Each line carries a hash of itself and of the line before it.
CREATE TABLE audit (
  seq int PRIMARY KEY,
  actor text NOT NULL,
  action text NOT NULL,
  detail text NOT NULL,
  previous text NOT NULL,
  hash text NOT NULL
);
CREATE FUNCTION line_hash(seq int, actor text, action text, detail text, previous text) RETURNS text
  LANGUAGE sql IMMUTABLE AS $$ SELECT encode(sha256(convert_to(json_build_array(seq, actor, action, detail, previous)::text, 'UTF8')), 'hex') $$;

CREATE FUNCTION write_audit(p_actor text, p_action text, p_detail text) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
  v_seq int; v_previous text;
BEGIN
  LOCK TABLE audit IN EXCLUSIVE MODE; -- one writer at a time, so the chain cannot fork
  SELECT seq, hash INTO v_seq, v_previous FROM audit ORDER BY seq DESC LIMIT 1;
  v_seq := coalesce(v_seq, 0) + 1;
  v_previous := coalesce(v_previous, 'start');
  INSERT INTO audit VALUES (v_seq, p_actor, p_action, p_detail, v_previous, line_hash(v_seq, p_actor, p_action, p_detail, v_previous));
END $$;

-- The first line whose hash or link is wrong, or nothing if the chain is complete.
CREATE FUNCTION first_broken_line() RETURNS int LANGUAGE sql AS $$
  SELECT min(seq) FROM (
    SELECT seq, hash = line_hash(seq, actor, action, detail, previous)
             AND previous = coalesce(lag(hash) OVER (ORDER BY seq), 'start')
             AND seq = row_number() OVER (ORDER BY seq) AS ok
    FROM audit) x WHERE NOT ok $$;

-- The application may read the log and add to it through the function. It may not touch the table.
CREATE ROLE app NOLOGIN;
GRANT SELECT ON audit TO app;

-- The anchor lives next to the log and is always kept up to date. That sounds helpful.
CREATE TABLE anchor_inside (line text);
CREATE FUNCTION keep_anchor() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  DELETE FROM anchor_inside;
  INSERT INTO anchor_inside SELECT seq || ' ' || hash FROM audit ORDER BY seq DESC LIMIT 1;
  RETURN NULL;
END $$;
CREATE TRIGGER keep_anchor AFTER INSERT OR UPDATE OR DELETE ON audit FOR EACH STATEMENT EXECUTE FUNCTION keep_anchor();

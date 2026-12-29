-- Rename the column "tier" to "plan" while two versions of the application are running.
-- Step 1, expand: add the new column and keep both in step, whichever one an application writes.
ALTER TABLE documents ADD COLUMN plan text;
CREATE FUNCTION keep_both() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN
    NEW.plan := coalesce(NEW.plan, NEW.tier);
    NEW.tier := coalesce(NEW.tier, NEW.plan);
  ELSIF NEW.tier IS DISTINCT FROM OLD.tier THEN NEW.plan := NEW.tier;
  ELSIF NEW.plan IS DISTINCT FROM OLD.plan THEN NEW.tier := NEW.plan;
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER keep_both BEFORE INSERT OR UPDATE ON documents FOR EACH ROW EXECUTE FUNCTION keep_both();

-- Step 2, fill the old rows.
UPDATE documents SET plan = tier WHERE plan IS NULL;

-- The old application still writes "tier", and the new one already writes "plan".
INSERT INTO documents (id, tenant, customer, title, tier, topic) VALUES (25, 'acme', 'C1', 'Written by the old version', 'gold', '{0.5,0.5,0}');
INSERT INTO documents (id, tenant, customer, title, plan, topic) VALUES (26, 'bolt', 'C2', 'Written by the new version', 'gold', '{0,0.5,0.5}');

-- Step 3, contract: nobody uses "tier" any more, so remove it.
CREATE OR REPLACE FUNCTION log_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    INSERT INTO change_log (document, op) VALUES (OLD.id, 'delete');
    RETURN OLD;
  END IF;
  INSERT INTO change_log (document, op, tenant, customer, title, plan, topic)
  VALUES (NEW.id, 'put', NEW.tenant, NEW.customer, NEW.title, NEW.plan, NEW.topic);
  RETURN NEW;
END $$;
DROP TRIGGER keep_both ON documents;
ALTER TABLE documents DROP COLUMN tier;

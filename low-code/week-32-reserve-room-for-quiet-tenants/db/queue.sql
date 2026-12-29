CREATE TABLE jobs (
  id int PRIMARY KEY, tenant text, deadline int, retries int, claimed boolean DEFAULT false
);
-- At tick 10, a retry and an abandoned request sit ahead of a burst.
INSERT INTO jobs(id,tenant,deadline,retries) VALUES
 (1,'bulk',20,2),(2,'bulk',10,0),(3,'bulk',20,0),(4,'bulk',20,0),
 (5,'bulk',20,0),(6,'bulk',20,0),(7,'desk',12,0),(8,'desk',12,1);

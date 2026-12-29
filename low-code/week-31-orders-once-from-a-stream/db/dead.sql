-- One line per message, as key|message, ready for kafka-send.
\pset tuples_only
\pset format unaligned
SELECT key || '|' || json_build_object('reason', reason, 'partition', part, 'offset', off, 'message', body) FROM shop.dead ORDER BY part, off;

COPY (SELECT o.id, o.state, o.amount, coalesce(sum(p.amount), 0) AS paid, count(p.*) AS payments
      FROM shop.orders o LEFT JOIN shop.payments p ON p.order_id = o.id GROUP BY o.id ORDER BY o.id) TO STDOUT (FORMAT csv, HEADER);

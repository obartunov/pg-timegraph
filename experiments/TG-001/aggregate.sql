SELECT g, sum(amount) AS total FROM trace_lab.items WHERE amount>900 GROUP BY g ORDER BY g;

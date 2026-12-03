UPDATE trace_lab.items SET amount=amount+1 WHERE id=101 RETURNING amount;

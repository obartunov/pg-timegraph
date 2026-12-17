UPDATE tg_d04 SET v=v+10 WHERE id=1 AND eligible=true RETURNING v;

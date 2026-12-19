UPDATE tg_d01 SET v=v+10 WHERE id=1 AND eligible=true RETURNING v;

UPDATE tg_d03 SET v=v+10 WHERE id=1 AND eligible=true RETURNING v;

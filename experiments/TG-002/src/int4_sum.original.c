Datum
int4_sum(PG_FUNCTION_ARGS)
{
	int64		oldsum;
	int64		newval;

	if (PG_ARGISNULL(1))
	{
		/* NULL value being aggregated, so return state unchanged */
		PG_RETURN_ARG(0);
	}

	if (PG_ARGISNULL(0))
	{
		/* This is the first non-null input. */
		PG_RETURN_INT64((int64) PG_GETARG_INT32(1));
	}

	oldsum = PG_GETARG_INT64(0);

	/* OK to do the addition. */
	if (unlikely(pg_add_s64_overflow(oldsum, (int64) PG_GETARG_INT32(1),
									 &newval)))
		ereport(ERROR,
				(errcode(ERRCODE_NUMERIC_VALUE_OUT_OF_RANGE),
				 errmsg("bigint out of range")));

	PG_RETURN_INT64(newval);
}

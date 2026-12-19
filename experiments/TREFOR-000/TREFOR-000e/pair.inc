        /* Experimental token: 'P' or 'Z', byte length of key, ':', key, value.
         * These entries replace V and N. Leave the separate K entry in place.
         * For these small fixtures only. Not binary compatible with stock GIN.
         */
        {
            int klen = HSTORE_KEYLEN(hsent, i);
            bool isnull = HSTORE_VALISNULL(hsent, i);
            int vlen = isnull ? 0 : HSTORE_VALLEN(hsent, i);
            char length[32];
            int ndigits = snprintf(length, sizeof(length), "%d:", klen);
            int len = ndigits + klen + vlen;
            char *buf = palloc(len);

            memcpy(buf, length, ndigits);
            memcpy(buf + ndigits, HSTORE_KEY(hsent, ptr, i), klen);
            if (!isnull)
                memcpy(buf + ndigits + klen, HSTORE_VAL(hsent, ptr, i), vlen);
            item = makeitem(buf, len, isnull ? 'Z' : 'P');
            pfree(buf);
        }

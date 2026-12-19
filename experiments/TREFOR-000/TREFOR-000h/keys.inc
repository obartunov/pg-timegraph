        {
            int k;
            *nentries /= 2;
            for (k = 0; k < *nentries; k++)
                entries[k] = entries[2 * k];
        }

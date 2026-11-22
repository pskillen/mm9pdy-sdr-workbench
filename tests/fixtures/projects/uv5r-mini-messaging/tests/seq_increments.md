# seq-increments

The sequence number of a send is the previous send's plus one. It restarts when the sending radio is power-cycled,
which the "Power cycled" marker records. A restart with no marker between the two sends is a warning.

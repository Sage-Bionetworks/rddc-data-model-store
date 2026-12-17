"""Source adapters, one per format, each turning a release into table rows.

An adapter is a module with a function read(paths, prefix) that takes the
files of a release and yields (table, row) pairs, with rows in the column
order of rddc_dms.model.TABLES.
"""

from rddc_dms.adapters import mondo, obo, rxnorm, snomedct

ADAPTERS = {
    "hp": obo,
    "mondo": mondo,
    "rxnorm": rxnorm,
    "snomedct": snomedct,
}

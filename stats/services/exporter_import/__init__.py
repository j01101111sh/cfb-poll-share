"""Turn CollegeFootballData web exporter CSVs into a replayable snapshot.

The exporter is the API behind a form: each dataset is one API endpoint with the
JSON flattened to columns. These modules rebuild the JSON the syncs parse and
write it as a snapshot folder, so ``seed_dev_data`` replays it through the normal
parsers. Nothing here touches the network or the database.
"""

"""Signals the stats app sends for other apps to listen to."""

from django.dispatch import Signal

# Sent once when a sync run finishes with every resource done. Receivers get
# ``sender=SyncRun``, ``run`` (the SyncRun), ``season`` (int) and ``weeks``
# (sorted list[int] of the weeks whose data changed). E9-01 grades picks on it.
sync_completed = Signal()

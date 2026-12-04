"""Signals the stats app sends for other apps to listen to."""

from django.dispatch import Signal

# Sent once when a sync run finishes with every resource done. Receivers get
# ``sender=SyncRun``, ``run`` (the SyncRun), ``season`` (int) and ``weeks``
# (sorted list[int] of the weeks whose data changed). E9-01 grades picks on it.
sync_completed = Signal()

# Sent after the commit that stores a changed kickoff. Receivers get
# ``sender=Game``, ``game`` (the Game) and ``change`` (the KickoffChange). The
# lock scheduler (E8-05) re-times pre-kickoff locks on it.
kickoff_changed = Signal()

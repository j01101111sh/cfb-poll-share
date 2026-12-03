from django.tasks.backends.base import BaseTaskBackend

class ImmediateBackend(BaseTaskBackend):
    worker_id: str

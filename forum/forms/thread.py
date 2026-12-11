"""The new-thread form."""

from django import forms

from forum.forms.reply import MARKDOWN_HELP
from forum.models import MAX_BODY_LENGTH, MAX_TITLE_LENGTH


class ThreadForm(forms.Form):
    """A title, the opening message and what the thread is about, if anything.

    The team and game arrive as hidden ids (from "Discuss" links); the ranking
    is a pasted link or code, checked by ``forum.services.links``.
    """

    title = forms.CharField(label="Title", max_length=MAX_TITLE_LENGTH, strip=True)
    body = forms.CharField(
        label="Message",
        max_length=MAX_BODY_LENGTH,
        strip=True,
        widget=forms.Textarea(attrs={"rows": 8}),
        help_text=MARKDOWN_HELP,
    )
    ranking = forms.CharField(
        label="Ranking link (optional)",
        required=False,
        max_length=200,
        help_text="Paste a ranking's link to attach it to the thread.",
    )
    team = forms.IntegerField(required=False, widget=forms.HiddenInput)
    game = forms.IntegerField(required=False, widget=forms.HiddenInput)

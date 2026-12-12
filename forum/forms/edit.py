"""The post edit form."""

from django import forms

from forum.forms.reply import MARKDOWN_HELP
from forum.models import MAX_BODY_LENGTH


class EditPostForm(forms.Form):
    """The new text of a post."""

    body = forms.CharField(
        label="Your post",
        max_length=MAX_BODY_LENGTH,
        strip=True,
        widget=forms.Textarea(attrs={"rows": 8}),
        help_text=MARKDOWN_HELP,
    )

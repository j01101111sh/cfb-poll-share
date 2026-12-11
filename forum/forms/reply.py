"""The reply form."""

from django import forms

from forum.models import MAX_BODY_LENGTH

MARKDOWN_HELP = (
    "Markdown: **bold**, *italic*, `code`, lists, > quotes and "
    "[links](https://example.com). HTML is not allowed."
)


class ReplyForm(forms.Form):
    """The text of a reply."""

    body = forms.CharField(
        label="Your reply",
        max_length=MAX_BODY_LENGTH,
        strip=True,
        widget=forms.Textarea(attrs={"rows": 5}),
        help_text=MARKDOWN_HELP,
    )

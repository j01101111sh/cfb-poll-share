"""The search and filter bar on the rankings page."""

from collections.abc import Mapping

from django import forms

from rankings.services.gallery_filter import KIND_CHOICES, GalleryFilters, parse_kind

MAX_QUERY_LENGTH = 100


class GalleryFilterForm(forms.Form):
    """Search by title or owner, and narrow by kind and predictive status.

    ``tab`` and ``sort`` ride along as hidden fields so applying a filter keeps
    the viewer on the same tab and order.
    """

    q = forms.CharField(required=False, label="Search", max_length=MAX_QUERY_LENGTH)
    kind = forms.ChoiceField(
        required=False,
        label="Kind",
        choices=[("", "Any kind"), *KIND_CHOICES],
    )
    predictive = forms.BooleanField(required=False, label="Predictive only")
    tab = forms.CharField(required=False, widget=forms.HiddenInput)
    sort = forms.CharField(required=False, widget=forms.HiddenInput)

    def __init__(self, data: Mapping[str, str] | None = None) -> None:
        """Bind to the query string when there is one."""
        super().__init__(data or None)

    def filters(self) -> GalleryFilters:
        """Return the filters to apply; an invalid form applies none."""
        if not self.is_valid():
            return GalleryFilters()
        return GalleryFilters(
            query=self.cleaned_data["q"].strip(),
            kind=parse_kind(self.cleaned_data["kind"]),
            predictive=bool(self.cleaned_data["predictive"]),
        )

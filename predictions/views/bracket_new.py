"""Preview a model's bracket for a field, then lock it in."""

import logging
from typing import Any, cast

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import ValidationError
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.views import View

from accounts.models import User
from predictions.forms.bracket import NewBracketForm
from predictions.models import PlayoffField, PredictiveModel
from predictions.services.access import require_model_edit
from predictions.services.bracket_build import (
    BracketPlan,
    create_bracket,
    default_name,
    preview_bracket,
)
from predictions.services.bracket_view import school_names

logger = logging.getLogger(__name__)


class NewBracketView(LoginRequiredMixin, View):
    """GET ``?model=<slug>`` previews the bracket; POST locks it in.

    Only the model's owner may open or submit it (403 for anyone else, staff
    included). The preview stores nothing and does not lock the model. The
    POST makes every pick at once and the bracket is locked from that moment.
    """

    http_method_names = ["get", "post"]  # noqa: RUF012  # Django declares this as a plain list
    template_name = "predictions/bracket_new.html"

    def _field(self, season: int, format_slug: str) -> PlayoffField:
        """Return the field or raise 404."""
        return get_object_or_404(
            PlayoffField.objects.all(),
            season_id=season,
            format_slug=format_slug,
        )

    def _render(
        self,
        request: HttpRequest,
        field: PlayoffField,
        model: PredictiveModel,
        form: NewBracketForm,
    ) -> HttpResponse:
        """Render the preview, or the reason there is none."""
        plan: BracketPlan | None = None
        problem = ""
        try:
            plan = preview_bracket(model, field)
        except ValidationError as error:
            problem = " ".join(error.messages)
        names = (
            school_names(
                {team for pick in plan.picks for team in (pick.home, pick.away)}
            )
            if plan
            else {}
        )
        rounds = []
        if plan is not None:
            for rnd in plan.format.rounds:
                rounds.append(
                    (
                        rnd,
                        [
                            (pick, names.get(pick.home, "?"), names.get(pick.away, "?"))
                            for pick in plan.picks
                            if pick.round == rnd.number
                        ],
                    )
                )
        context: dict[str, Any] = {
            "field": field,
            "model": model,
            "form": form,
            "plan": plan,
            "problem": problem,
            "rounds": rounds,
            "names": names,
        }
        return render(request, self.template_name, context)

    def _model(self, request: HttpRequest, slug: str) -> PredictiveModel:
        """Return the model named by ``slug``, which the viewer must own."""
        model = get_object_or_404(PredictiveModel, slug=slug)
        require_model_edit(request.user, model)
        return model

    def get(self, request: HttpRequest, season: int, format_slug: str) -> HttpResponse:
        """Preview the bracket ``?model=`` would make now."""
        field = self._field(season, format_slug)
        slug = request.GET.get("model", "")
        if not slug:
            raise Http404
        model = self._model(request, slug)
        form = NewBracketForm(
            PredictiveModel.objects.filter(pk=model.pk),
            initial={"model": model.slug, "name": default_name(model, field)},
        )
        return self._render(request, field, model, form)

    def post(self, request: HttpRequest, season: int, format_slug: str) -> HttpResponse:
        """Lock the bracket in and open it."""
        field = self._field(season, format_slug)
        model = self._model(request, request.POST.get("model", ""))
        form = NewBracketForm(PredictiveModel.objects.filter(pk=model.pk), request.POST)
        if form.is_valid():
            try:
                bracket = create_bracket(
                    cast(User, request.user),
                    model,
                    field,
                    name=form.cleaned_data["name"],
                    visibility=form.cleaned_data["visibility"],
                )
            except ValidationError as error:
                form.add_error(None, error)
            else:
                messages.success(
                    request, "Your bracket is locked. Its picks can no longer change."
                )
                return HttpResponseRedirect(
                    reverse("predictions:bracket", args=[bracket.slug])
                )
        return self._render(request, field, model, form)

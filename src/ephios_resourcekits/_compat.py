from xml.sax.saxutils import escape

from django import forms
from django.db import models
from django_select2.forms import Select2MultipleWidget
from reportlab.platypus import Paragraph as ReportLabParagraph

from ephios.core import signals as core_signals

page_buttons = getattr(core_signals, "page_buttons", None)
next_page = getattr(core_signals, "next_page", None)


def next_page_url(request, after, default=None, **context):
    """Return the next URL offered by an optional core next_page hook, or default."""
    core_next_page_url = getattr(core_signals, "next_page_url", None)
    if core_next_page_url is not None:
        return core_next_page_url(request, after, default=default, **context)
    if next_page is not None:
        for __, url in next_page.send(sender=None, request=request, after=after, **context):
            if url:
                return url
    return default


def choose_many(queryset, label, **kwargs):
    return forms.ModelMultipleChoiceField(
        queryset=queryset,
        required=False,
        label=label,
        widget=Select2MultipleWidget,
        **kwargs,
    )


def foreign_key(to, on_delete, related_name=None, verbose_name=None, **options):
    """A nullable foreign key; its index is declared and named in Meta.indexes."""
    options = {"null": True, "blank": True, "db_index": False} | options
    return models.ForeignKey(
        to, on_delete, related_name=related_name, verbose_name=verbose_name, **options
    )


def indexes(prefix, *fields):
    """A named index on each of these foreign keys."""
    return [models.Index(fields=[field], name=f"{prefix}_{field}_idx") for field in fields]


def safe_paragraph(text, *args, **kwargs):
    """Return a ReportLab Paragraph with XML characters escaped safely."""
    return ReportLabParagraph(escape(str(text)), *args, **kwargs)

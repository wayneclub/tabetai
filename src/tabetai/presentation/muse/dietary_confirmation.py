"""Shared visible confirmation cue, independent of detected ingredient warnings."""
from tabetai.domain.signals.diet import dietary_confirmation
from tabetai.localization.i18n import _t
from tabetai.presentation.muse.common import _esc


def confirmation_text(args, stored=None):
    if required := dietary_confirmation(args,stored):
        key = "allergy_confirmation_required" if required["kind"] == "allergy" else "dietary_confirmation_required"
        return _t(args,key)
    return ""


def confirmation_alert(args, stored=None):
    """Normal non-collapsible text, before recommendations or a verdict."""
    text = confirmation_text(args, stored)
    return f'<div class="dietary-alert" role="alert">{_esc(text)}</div>\n' if text else ""

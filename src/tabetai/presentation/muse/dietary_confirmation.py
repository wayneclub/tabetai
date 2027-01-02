"""Shared visible confirmation cue, independent of detected ingredient warnings."""
from tabetai.domain.signals.diet import dietary_confirmation
from tabetai.localization.i18n import _t


def confirmation_text(args, stored=None):
    if required := dietary_confirmation(args,stored):
        key = "allergy_confirmation_required" if required["kind"] == "allergy" else "dietary_confirmation_required"
        return _t(args,key)
    return ""

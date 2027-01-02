"""
Fichier : signals.py
Projet : SMARTOPS (Core Application)
Application : activity
Auteur : Mohamed Ouedarbi
Version : 1.0
Description : Connexions, déconnexions et changements de mot de passe dans le journal d'activité.
"""

from django.contrib.auth import get_user_model
from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed
from django.db.models.signals import post_save

from activity.models import ActivityEntry


def on_login(sender, request, user, **kwargs):
    from activity.recorder import record_user_event
    record_user_event(ActivityEntry.LOGIN, user, request, actor=user)


def on_logout(sender, request, user, **kwargs):
    from activity.recorder import record_user_event
    if user is not None:
        record_user_event(ActivityEntry.LOGOUT, user, request, actor=user)


def on_login_failed(sender, credentials, request=None, **kwargs):
    from activity.recorder import record_login_failure
    record_login_failure(credentials.get(get_user_model().USERNAME_FIELD), request)


def on_user_saved(sender, instance, created, raw=False, **kwargs):
    """
    Mot de passe changé : set_password() garde la valeur saisie dans `_password` jusqu'à la fin de save(). Ce n'est
    pas le cas quand Django recalcule seulement l'empreinte à la connexion, qui n'est donc pas notée.
    """
    from activity.recorder import record_user_event
    if not created and not raw and instance._password is not None:
        record_user_event(ActivityEntry.PASSWORD, instance)


def connect_signals():
    """Appelée par ActivityConfig.ready()."""
    user_logged_in.connect(on_login, dispatch_uid='activity.login')
    user_logged_out.connect(on_logout, dispatch_uid='activity.logout')
    user_login_failed.connect(on_login_failed, dispatch_uid='activity.login_failed')
    post_save.connect(on_user_saved, sender=get_user_model(), dispatch_uid='activity.password')

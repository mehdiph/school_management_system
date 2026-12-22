from django.utils.functional import SimpleLazyObject


def unseen(request):
    """
    ``online_unseen``: online events that are live, start soon or are
    postponed, and are new or changed for the logged-in student (Phase 2, D11;
    ``selectors.unseen_count``). Lazy, like
    ``blog_can_write``: its two queries (the current enrolment, then the
    events) run only on a page whose template reads it, the student sidebar.
    """

    user = getattr(request, "user", None)

    def count():
        if user is None or not user.is_authenticated or getattr(user, "role", "") != "student":
            return 0
        profile = getattr(user, "student_profile", None)
        if profile is None:
            return 0
        from .selectors import unseen_count

        return unseen_count(profile)

    return {"online_unseen": SimpleLazyObject(count)}

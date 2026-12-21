from collections import defaultdict

from django.db.models import Sum

from repositories.models import Repository
from .models import RepositoryLanguage


def get_language_usage(user):
    """Return language usage for a user's repositories.

    Uses byte counts from RepositoryLanguage, so the percentage reflects how
    much code was written in each language (code volume), not how many repos
    use it. Falls back to repository counts by primary_language only when no
    byte-level language data exists.

    Returns a list of {"language", "bytes", "percentage"} sorted by
    percentage descending.
    """
    repos = Repository.objects.filter(user=user)

    rows = list(
        RepositoryLanguage.objects.filter(repository__user=user)
        .values("language")
        .annotate(total_bytes=Sum("bytes"))
        .order_by("-total_bytes")
    )
    total_bytes = sum(row["total_bytes"] or 0 for row in rows)

    if total_bytes > 0:
        return [
            {
                "language": row["language"],
                "bytes": row["total_bytes"] or 0,
                "percentage": round((row["total_bytes"] or 0) / total_bytes * 100, 2),
            }
            for row in rows
        ]

    # Fallback: no byte data yet, estimate usage from primary language counts
    counts = defaultdict(int)
    primary_languages = (
        repos.exclude(primary_language__isnull=True)
        .exclude(primary_language="")
        .values_list("primary_language", flat=True)
    )
    for language in primary_languages:
        counts[language] += 1

    total_repos = sum(counts.values())
    if total_repos == 0:
        return []

    usage = [
        {
            "language": language,
            "bytes": 0,
            "percentage": round(count / total_repos * 100, 2),
        }
        for language, count in counts.items()
    ]
    usage.sort(key=lambda item: item["percentage"], reverse=True)
    return usage

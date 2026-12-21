from .models import ProjectCategory
from .ai_service import AICategoryService
from repositories.models import Repository
from django.contrib.auth import get_user_model
from django.db import transaction

User = get_user_model()


class CategoryService:
    """Service for categorizing repositories"""

    def __init__(self):
        self.ai = AICategoryService()
        self.category_map = self._get_category_map()
        # Pre-sort keys longest-first so multi-word/more specific keys
        # (e.g. "react native") win over short, generic ones (e.g. "c", "r")
        # when we fall back to substring matching.
        self._sorted_keys = sorted(self.category_map, key=len, reverse=True)

    def _get_category_map(self):
        """Get the mapping of languages to categories - matching the model choices"""
        return {
            # Web Development
            "html": "Web",
            "css": "Web",
            "javascript": "Web",
            "typescript": "Web",
            "react": "Web",
            "vue": "Web",
            "angular": "Web",
            "svelte": "Web",
            "nextjs": "Web",
            "nuxt": "Web",
            "tailwind": "Web",
            "bootstrap": "Web",
            "django": "Web",
            "flask": "Web",
            "fastapi": "Web",
            "node": "Web",
            "express": "Web",
            "php": "Web",
            "laravel": "Web",
            "ruby": "Web",
            "rails": "Web",
            # Mobile Development
            "swift": "Mobile",
            "flutter": "Mobile",
            "react native": "Mobile",
            "android": "Mobile",
            "ios": "Mobile",
            "mobile": "Mobile",
            "kotlin": "Mobile",
            # Desktop Development
            "c#": "Desktop",
            ".net": "Desktop",
            "c++": "Desktop",
            "electron": "Desktop",
            "qt": "Desktop",
            "gtk": "Desktop",
            "winforms": "Desktop",
            "wpf": "Desktop",
            # AI / Machine Learning
            "tensorflow": "AI",
            "pytorch": "AI",
            "jupyter": "AI",
            "numpy": "AI",
            "pandas": "AI",
            "scikit": "AI",
            "machine learning": "AI",
            "ai": "AI",
            "data science": "AI",
            "keras": "AI",
            "opencv": "AI",
            "nlp": "AI",
            # API / Backend
            "rest": "API",
            "api": "API",
            "graphql": "API",
            "spring": "API",
            "java": "API",
            "go": "API",
            "rust": "API",
            # CLI / Terminal
            "cli": "CLI",
            "terminal": "CLI",
            "bash": "CLI",
            "shell": "CLI",
            "zsh": "CLI",
            "powershell": "CLI",
            # IoT / Embedded
            "iot": "IoT",
            "embedded": "IoT",
            "arduino": "IoT",
            "raspberry": "IoT",
            "firmware": "IoT",
            # Game Development
            "unity": "Game",
            "unreal": "Game",
            "godot": "Game",
            "game": "Game",
            "cocos": "Game",
            # Library / Framework
            "library": "Library",
            "framework": "Library",
            "sdk": "Library",
            "toolkit": "Library",
            # Database
            "sql": "API",
            "postgresql": "API",
            "mysql": "API",
            "mongodb": "API",
            "redis": "API",
            "elasticsearch": "API",
            "database": "API",
            # Security
            "security": "API",
            "penetration": "API",
            "cryptography": "API",
            "pentest": "API",
            "auth": "API",
            "oauth": "API",
            # Python
            "python": "AI",
            # Default / long tail (duplicate keys collapse to one entry each,
            # which is fine since they all map to the same category)
            "perl": "CLI",
            "elixir": "Web",
            "erlang": "Web",
            "haskell": "CLI",
            "scala": "API",
            "clojure": "Web",
            "assembly": "IoT",
            "lua": "Game",
            # NOTE: single-letter keys ("r", "c", "system") were removed.
            # They matched as substrings of unrelated language names
            # (e.g. "c" matched inside "TypeScript", "JavaScript", "C#";
            # "r" matched inside almost any string containing that letter),
            # which was silently misclassifying repositories. If you want
            # R or bare C to map somewhere, they need to go through the
            # exact-match branch below instead of the fuzzy fallback.
        }

    def get_category_for_language(self, language):
        """Get category for a given language"""
        if not language:
            return None

        language_lower = language.lower().strip()

        # Check for exact match first
        if language_lower in self.category_map:
            return self.category_map[language_lower]

        # Check for partial matches, longest key first, so specific keys
        # (e.g. "react native") take priority over short, generic ones.
        # Keys of length <= 2 are excluded from substring fallback matching
        # entirely -- short keys like "r"/"c"/"go" match as substrings of
        # unrelated words (e.g. "go" inside "django", "mongo", "algorithm")
        # and should only ever be trusted on an exact match, handled above.
        for key in self._sorted_keys:
            if len(key) <= 2:
                continue
            if key in language_lower:
                return self.category_map[key]

        return "Other"

    def calculate_confidence(self, repo, category):
        """Calculate confidence score for categorization"""
        if not repo.primary_language:
            return 50

        # Higher confidence for specific languages
        high_confidence = 95
        medium_confidence = 80
        low_confidence = 65

        # Check if language is a specific match
        language_lower = repo.primary_language.lower()

        # High confidence for clear matches
        if language_lower in [
            "python",
            "javascript",
            "typescript",
            "java",
            "c#",
            "c++",
            "ruby",
            "go",
            "rust",
            "swift",
            "kotlin",
            "php",
            "html",
            "css",
            "react",
            "vue",
            "angular",
            "django",
            "flask",
        ]:
            return high_confidence

        # Medium confidence for framework matches
        if any(
            framework in language_lower
            for framework in [
                "django",
                "flask",
                "react",
                "vue",
                "angular",
                "spring",
                "laravel",
                "rails",
                "unity",
                "unreal",
                "godot",
            ]
        ):
            return medium_confidence

        # Low confidence for others
        return low_confidence

    def categorize_all_repositories(self, repositories=None):
        """Categorize repositories with AI, with a language-based fallback.

        Each repository gets one category. Old categories for a repository are
        removed so a re-sync never leaves stale categories behind.
        """
        if repositories is None:
            repos = list(
                Repository.objects.select_related("user").prefetch_related("languages")
            )
        else:
            repos = list(repositories)

        # Call the AI outside the DB transaction so no locks are held during
        # network requests.
        ai_results = self.ai.categorize_repositories(repos)

        count = 0
        with transaction.atomic():
            for repo in repos:
                if repo.id in ai_results:
                    category_name, confidence = ai_results[repo.id]
                else:
                    category_name = self.get_category_for_language(
                        repo.primary_language
                    )
                    if not category_name:
                        continue
                    confidence = self.calculate_confidence(repo, category_name)

                ProjectCategory.objects.filter(repository=repo).exclude(
                    category=category_name
                ).delete()
                ProjectCategory.objects.update_or_create(
                    repository=repo,
                    category=category_name,
                    defaults={"confidence": confidence},
                )
                count += 1

        return count

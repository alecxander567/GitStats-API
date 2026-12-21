import json
import logging
import os
import re

import requests

from .models import ProjectCategory

logger = logging.getLogger(__name__)

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_MODEL = "openai/gpt-4o-mini"
BATCH_SIZE = 15

CATEGORIES = [choice.value for choice in ProjectCategory.CategoryChoices]


def _extract_json(text):
    """Parse JSON from an AI reply, with or without markdown fences."""
    if not text:
        return None

    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)

    try:
        return json.loads(text)
    except (ValueError, TypeError):
        pass

    for start_char, end_char in (("{", "}"), ("[", "]")):
        start = text.find(start_char)
        end = text.rfind(end_char)
        if start != -1 and end != -1 and end > start:
            try:
                return json.loads(text[start : end + 1])
            except (ValueError, TypeError):
                continue

    return None


class AICategoryService:
    """Categorize repositories with a language model through OpenRouter."""

    def __init__(self):
        self.api_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
        self.model = (
            os.environ.get("AI_MODEL")
            or os.environ.get("OPENROUTER_MODEL")
            or DEFAULT_MODEL
        )

    @property
    def available(self):
        provider = os.environ.get("AI_PROVIDER", "openrouter").strip().lower()
        return bool(self.api_key) and provider == "openrouter"

    def _repo_payload(self, repo):
        languages = []
        try:
            all_languages = sorted(
                repo.languages.all(),
                key=lambda item: item.bytes or 0,
                reverse=True,
            )
            languages = [
                item.language for item in all_languages[:3] if item.language
            ]
        except Exception:
            languages = []

        return {
            "id": repo.id,
            "name": repo.name,
            "description": (repo.description or "")[:300],
            "primary_language": repo.primary_language or "",
            "languages": languages,
        }

    def _build_prompt(self, repos):
        payload = [self._repo_payload(repo) for repo in repos]
        return (
            "Categorize each software repository into exactly one category "
            f"from this list: {', '.join(CATEGORIES)}.\n"
            "Category definitions: Web = websites and web apps; Mobile = mobile "
            "apps; Desktop = desktop apps; AI = machine learning, data science, "
            "LLM or AI tools; API = APIs, backend services, databases, security "
            "services; CLI = command line tools and scripts; IoT = embedded "
            "hardware, sensors and firmware; Game = games and game engines; "
            "Library = reusable libraries, SDKs, frameworks and packages; "
            "Other = none of these.\n"
            "Use the repository name, description, primary language and "
            "languages to decide. Confidence must show how sure you are.\n"
            "Return only JSON in this format: "
            '{"results": [{"id": <repository id>, "category": "<category>", '
            '"confidence": <number from 0 to 100>}]}\n'
            f"Repositories: {json.dumps(payload)}"
        )

    def _categorize_batch(self, repos):
        response = requests.post(
            OPENROUTER_URL,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
                "HTTP-Referer": "https://git-stats-app.netlify.app",
                "X-Title": "Git Stats Updater",
            },
            json={
                "model": self.model,
                "temperature": 0,
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            "You are a precise repository classifier. "
                            "Reply with JSON only."
                        ),
                    },
                    {"role": "user", "content": self._build_prompt(repos)},
                ],
            },
            timeout=90,
        )
        response.raise_for_status()
        data = response.json()
        content = data["choices"][0]["message"]["content"]
        parsed = _extract_json(content)
        if parsed is None:
            raise ValueError("AI reply did not contain valid JSON")
        if isinstance(parsed, dict):
            return parsed.get("results", [])
        return parsed if isinstance(parsed, list) else []

    def categorize_repositories(self, repos):
        """Return {repository_id: (category, confidence)} for the repos.

        Repositories that the AI did not return are left out so the caller
        can fall back to the rule-based categorizer for them.
        """
        if not self.available:
            return {}

        repo_list = list(repos)
        categorized = {}

        for start in range(0, len(repo_list), BATCH_SIZE):
            batch = repo_list[start : start + BATCH_SIZE]
            try:
                results = self._categorize_batch(batch)
            except Exception as exc:
                logger.warning("AI categorization failed for a batch: %s", exc)
                continue

            batch_ids = {repo.id for repo in batch}
            for item in results:
                if not isinstance(item, dict):
                    continue
                try:
                    repo_id = int(item.get("id"))
                except (TypeError, ValueError):
                    continue
                if repo_id not in batch_ids:
                    continue

                raw_category = str(item.get("category", "")).strip()
                category = next(
                    (c for c in CATEGORIES if c.lower() == raw_category.lower()),
                    None,
                )
                if not category:
                    continue

                try:
                    confidence = float(item.get("confidence", 75))
                except (TypeError, ValueError):
                    confidence = 75.0
                confidence = max(0.0, min(100.0, confidence))

                categorized[repo_id] = (category, round(confidence, 2))

        return categorized

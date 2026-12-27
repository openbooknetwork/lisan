"""The task of the translation reviewer, one for a language: lisan's, on this book's base. It reviews whatever
wrote the language: the translator's work, or a model's drafts and the translator's strings."""

from lisan import tasks
from lisan.tasks import BookTask


class ReviewTranslation(tasks.ReviewTranslationTask, BookTask):
    dependencies = ("TranslatePagesStringsClaude", "TranslatePagesCloudflare", "TranslateStringsClaude")
